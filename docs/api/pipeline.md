# Lord-of-the-Mods
# `lotm.pipeline` — Zero-Copy Archive-to-AST Pipeline API

[← Back to Python API Reference](../python-api.md) | [`lotm.big`](big.md) | [`lotm.ini`](ini.md) | [`lotm.lua`](lua.md) | [`lotm.strings`](strings.md) | [`lotm.workspace`](workspace.md)

The `lotm.pipeline` package bridges `lotm.big`, `lotm.ini`, `lotm.lua`, `lotm.map`, and `lotm.strings` so `.ini`, `.inc`, `.str`, `.lua`, and `.map` entries can be parsed zero-copy from a `BigArchive` or `BigOverlay`, mutated, validated, formatted, or minified, and repacked into memory, disk, or standalone delta patch `.big` archives while preserving source character encodings and line endings (or `.map` compression state).

## Public Exports & Type Aliases

* **Session & Runner:** `ArchiveEditor`, `TransformResult`, `transform_archive`
* **Direct Archive Openers:** `open_ini_from_big`, `open_str_from_big`, `open_lua_from_big`, `open_map_from_big`
* **Stages & Protocol:** `EntryStage`, `IniAstStage`, `StrAstStage`, `FormatConfigStage`, `LuaAstStage`, `LuaFormatStage`, `LuaValidateStage`, `MapStage`
* **Type Aliases:**
  * `ArchiveHandle`: `BigArchive | BigOverlay`
  * `ArchiveInput`: `str | os.PathLike[str] | BigArchive | BigOverlay`

> **Memory Note:** `ArchiveEditor.save()` (and `transform_archive(..., output_file=...)` with `patch_only=False`) streams untouched source entries directly from their on-disk `.big` byte offsets in 1 MiB chunks via `BigPacker.pack_from_sources()`, keeping memory overhead proportional only to staged edits rather than the full archive size. `ArchiveEditor.to_memory()` and `transform_archive(..., output_file=None)` still materialise the full merged archive in RAM; use `to_patch_memory()` / `save_patch()` or `patch_only=True` when emitting minimal in-memory delta patches.

---

## Direct Archive Entry Openers

Standalone zero-copy helpers bridging `lotm.big` (`Path`, `str`, `BigArchive`, or `BigOverlay`) with `lotm.ini`, `lotm.strings`, and `lotm.lua` without coupling `lotm.big` to any parser domain:

* **`open_ini_from_big(archive: ArchiveInput, entry_name: str, *, strict: bool = False, max_bytes: int | None = None) -> ConstructFile`**: Resolves and reads a `.ini` or `.inc` entry (bounded upfront to `max_bytes` / `MAX_INI_FILE_SIZE`) and parses it zero-copy into a `ConstructFile`.
* **`open_str_from_big(archive: ArchiveInput, entry_name: str, *, strict: bool = False, max_bytes: int | None = None) -> StrDocument`**: Resolves and reads a `.str` entry (bounded upfront to `max_bytes` / `MAX_STR_FILE_SIZE`) and parses it zero-copy into a `StrDocument`.
* **`open_lua_from_big(archive: ArchiveInput, entry_name: str, *, strict: bool = False, allow_ini_comments: bool = False, dialect: LuaDialectInput = "4.0", max_bytes: int | None = None) -> LuaDocument`**: Resolves and reads a `.lua` entry (bounded upfront to `max_bytes` / `MAX_LUA_SCRIPT_SIZE`) and parses it zero-copy into a `LuaDocument`.
* **`open_map_from_big(archive: ArchiveInput, entry_name: str, *, max_bytes: int | None = None) -> MapFile`**: Resolves and reads a `.map` entry (bounded upfront to `max_bytes` / `MAX_MAP_UNCOMPRESSED_SIZE`) and parses it zero-copy into a handle-free `MapFile`.
* **`MapStage(mutator=None, compressed=None, max_bytes=None)`**: Pluggable `EntryStage` for `.map` entries; preserves input compression when `compressed is None`.

All four helpers raise `FileNotFoundError` for missing filesystem paths, `BigEntryNotFoundError` for missing entries, `TypeError` for boolean or non-integer `max_bytes`, `ValueError` for out-of-range `max_bytes`, and domain `*SecurityError` / `*ParseError` on limit or strict syntax failures.

---

## `TransformResult`

Dataclass summarising staged entry changes and the resulting archive output:

* **`modified_entries: list[str]`** — Canonical BIG4 entry names (`\`-separated) modified relative to the source archive or overlay.
* **`added_entries: list[str]`** — Newly staged entry names not present in the source archive or overlay.
* **`removed_entries: list[str]`** — Entry names marked for removal from the source archive or overlay.
* **`output_bytes: bytes | None`** — Serialised `.big` archive bytes when emitted in memory, else `None`.
* **`output_path: Path | None`** — Destination `.big` file path when written atomically to disk, else `None`.

---

## `ArchiveEditor`

Stateful session class for composing multiple AST edits, batch formatting passes, custom binary stages, raw file additions, and removals over an archive or overlay.

```python
class ArchiveEditor:
    def __init__(self, source: str | os.PathLike[str] | BigArchive | BigOverlay) -> None
```

* When given a filesystem path, `ArchiveEditor` opens and owns the underlying `BigArchive` and releases it on `.close()` or context manager exit.
* When given an already-open `BigArchive` or `BigOverlay`, `ArchiveEditor` borrows the handle and leaves it open upon exit.
* Raises `FileNotFoundError` if a path does not exist, or `BigArchiveError` if a borrowed handle is already closed or closed mid-session.
* **Lightweight Dirty Tracking & Silent Warning Suppression:** Opening an entry via `open_ini()`, `open_str()`, or `open_lua()` records 16-byte BLAKE2b digests and does **not** count as an edit until mutated, explicitly formatted, or re-encoded. Read-only dirty queries (`has_changes`, `staged_entries`, `is_staged()`) suppress `LuaScriptWarning` during internal digest checks, while rendering/saving (`preview_entry_bytes()`, `save()`, `save_patch()`, `to_memory()`, `to_patch_memory()`) emits `LuaScriptWarning` whenever formatting falls back on malformed Lua.
* **Encoding & Line-Ending Preservation:** Modified `.ini`, `.inc`, `.str`, and `.lua` entries serialise back using their detected `source_encoding` (including UTF-8-SIG and UTF-16LE/BE BOMs) and `source_line_ending` (`\r\n` vs `\n`) unless overridden with `set_encoding()`. If new characters cannot be encoded in the target legacy codec (e.g., `cp1252`), `ArchiveEditor` emits a `UserWarning` and falls back to UTF-8.

### Lifecycle
* **Context Manager:** `with ArchiveEditor(source) as editor:`
* **`.closed -> bool`**: `True` once the editor session is closed.
* **`.close() -> None`**: Closes owned resources and marks the editor closed.

### Opening & Mutating ASTs
* **`open_ini(entry_name: str, *, strict: bool = False) -> ConstructFile`**: Parses a `.ini` or `.inc` entry zero-copy into a cached `ConstructFile` AST without marking it dirty. Repeated calls for the same case-insensitive path return the same live AST instance. If raw bytes were previously staged via `put_bytes()`, parses those staged bytes instead of the base archive.
* **`open_str(entry_name: str, *, strict: bool = False) -> StrDocument`**: Parses a `.str` localisation entry zero-copy via `lotm.strings` into a cached `StrDocument` AST with the same caching and dirty-tracking semantics.
* **`open_lua(entry_name: str, *, strict: bool = False, allow_ini_comments: bool = False, dialect: LuaDialectInput = "4.0") -> LuaDocument`**: Parses a `.lua` script entry zero-copy via `lotm.lua` into a cached mutable `LuaDocument` with strong exception safety (raw `put_bytes()` overrides are preserved if strict parsing fails).
* **`edit_ini(entry_name: str, mutator: Callable[[ConstructFile], None], *, strict: bool = False, format_options: IniFormatOptions | None = None) -> ConstructFile`**: Opens (or retrieves) the cached `ConstructFile`, invokes `mutator(doc)` in-place, and records optional `IniFormatOptions` for serialisation.
* **`edit_str(entry_name: str, mutator: Callable[[StrDocument], None], *, strict: bool = False, format_options: StrFormatOptions | None = None) -> StrDocument`**: Opens (or retrieves) the cached `StrDocument`, invokes `mutator(doc)` in-place, and records optional `StrFormatOptions`.
* **`edit_lua(entry_name: str, mutator: Callable[[LuaDocument], None], *, strict: bool = False, format_options: LuaFormatOptions | None = None, allow_ini_comments: bool = False, dialect: LuaDialectInput = "4.0") -> LuaDocument`**: Opens (or retrieves) the cached `LuaDocument`, invokes `mutator(doc)` in-place, and records optional `LuaFormatOptions`.
* **`open_map(entry_name: str, *, max_bytes: int | None = None) -> MapFile`**: Parses a `.map` entry zero-copy into a cached handle-free `MapFile` without marking it dirty until mutated or compression is changed.
* **`edit_map(entry_name: str, mutator: Callable[[MapFile], None], *, compressed: bool | None = None, max_bytes: int | None = None) -> MapFile`**: Opens (or retrieves) the cached `MapFile`, invokes `mutator(map_file)` in-place, and optionally overrides `EAR\0` RefPack compression state (toggling back to `doc.was_compressed` clears the compression override dirty flag).

### Interactive Session Controls
* **`.has_changes -> bool`**: `True` if any entry has pending AST mutations, formatting/encoding changes, raw `put_bytes` overrides, or removal markers.
* **`.staged_entries -> list[str]`**: Sorted canonical BIG4 names of all entries with pending edits, additions, or removals.
* **`is_staged(entry_name: str) -> bool`**: `True` if `entry_name` has pending modifications, additions, or a removal marker.
* **`discard(entry_name: str) -> bool`**: Evicts cached AST, format options, encoding override, raw `put_bytes` override, and removal marker for `entry_name`. Returns `True` if any cached or staged state existed.
* **`clear_staged() -> None`**: Discards all cached ASTs, staged byte overrides, and removal markers across the session.
* **`set_format_options(entry_name: str, options: IniFormatOptions | StrFormatOptions | LuaFormatOptions | None) -> None`**: Attaches or clears `IniFormatOptions` (`.ini`/`.inc`), `StrFormatOptions` (`.str`), or `LuaFormatOptions` (`.lua`) for `entry_name`, opening the entry lazily if needed.
* **`set_encoding(entry_name: str, encoding: str) -> None`**: Overrides the output codec (e.g. `"utf-8"`, `"utf-8-sig"`, `"cp1252"`, `"utf-16-le"`, `"utf-16-be"`) for a `.ini`, `.inc`, `.str`, or `.lua` entry.
* **`preview_entry_bytes(entry_name: str) -> bytes`**: Renders the effective bytes for `entry_name` using active format options and encoding (emitting `UserWarning` on UTF-8 fallback and `LuaScriptWarning` on malformed Lua fallback; returns original archive bytes if untouched; raises `BigArchiveError` if marked for removal).

### Batch Formatting, Stages & Raw Overrides
* **`format_entries(filter_pattern: str = "*", *, strict: bool = False, options: IniFormatOptions | None = None, str_options: StrFormatOptions | None = None, lua_options: LuaFormatOptions | None = None) -> list[str]`**: Loads and applies `IniFormatOptions` (`.ini`/`.inc`), `StrFormatOptions` (`.str`), and `LuaFormatOptions` (`.lua`, projecting shared fields from `options` with `allow_ini_comments=False` when `lua_options` is `None`) to all active entries matching `filter_pattern`. Returns canonical formatted entry names.
* **`apply_stage(stage: EntryStage, *, filter_pattern: str = "*", strict: bool = False) -> list[str]`**: Applies a pluggable `EntryStage` to all active entries matching both `filter_pattern` and `stage.matches(entry_name)`, composing cleanly on top of previously staged AST or raw edits without marking pass-through/unchanged entries dirty. Returns canonical transformed entry names.
* **`put_bytes(entry_name: str, data: Buffer) -> None`**: Stages a raw binary or text payload, replacing an existing entry or adding a new one (raises `ValueError` if `entry_name` is empty).
* **`remove(entry_name: str) -> bool`**: Marks `entry_name` as removed from full-archive outputs. Returns `True` if the entry existed and was active prior to removal.

### Serialisation & Atomic Writes
* **`to_memory(progress_callback=None) -> bytes`**: Serialises the full merged archive (unchanged base entries + staged edits/additions, excluding removed entries) into an in-memory BIG4 `bytes` buffer.
* **`save(output_file, progress_callback=None) -> TransformResult`**: Streams untouched entries directly from source `.big` archive byte ranges alongside staged edits/additions atomically into `output_file` via `BigPacker.pack_from_sources()` and `AtomicArchiveWriter`. Raises `ValueError` if `output_file` is an existing directory or aliases an open source/mounted archive, `FileNotFoundError` if its parent directory does not exist, and `BigCancelledError` if cancelled by `progress_callback`.
* **`to_patch_memory(progress_callback=None) -> bytes`**: Serialises only modified and added entries into a standalone BIG4 delta patch `bytes` buffer.
* **`save_patch(output_file, progress_callback=None) -> TransformResult`**: Writes a standalone BIG4 delta patch atomically to `output_file` (rejecting directory targets or aliasing an open source/mounted archive with `ValueError`).

```python
from lotm.ini import IniFormatOptions
from lotm.pipeline import ArchiveEditor
from lotm.strings import StrFormatOptions

with ArchiveEditor("01_ini.big") as editor:
    doc = editor.open_ini("data/ini/weapon.ini", strict=True)
    assert not editor.has_changes

    sword = doc.find_block("Weapon", "GondorSword")
    if sword is not None:
        sword.set_value("Damage", "120")

    editor.set_format_options("data/ini/weapon.ini", IniFormatOptions.canonical())
    editor.edit_str(
        "lang/lotr.str",
        lambda str_doc: str_doc.set_text("OBJECT:GondorSword", "Forged Gondor Sword"),
        format_options=StrFormatOptions.canonical(),
    )
    editor.put_bytes("data/ini/new_spell.ini", b"SpecialPower SpellTest\nEnd\n")
    editor.remove("data/ini/deprecated.inc")

    result = editor.save_patch("02_balance_patch.big")
    print(f"Modified: {result.modified_entries}, Added: {result.added_entries}")
```

---

## Pluggable Entry Stages

### `EntryStage` (Protocol)
Runtime-checkable `typing.Protocol` for modular archive entry transformations across configuration, localisation, and binary asset formats:

```python
class EntryStage(Protocol):
    def matches(self, entry_name: str) -> bool: ...
    def apply(self, entry_name: str, payload: Buffer, *, strict: bool = False) -> bytes: ...
```

### Built-In Stages
All built-in stages are frozen dataclasses implementing `EntryStage` and preserving detected `source_encoding` and `source_line_ending` (with `UserWarning` UTF-8 fallback):

* **`IniAstStage(mutator, extensions=(".ini", ".inc"), format_options=None)`**: Parses matching `.ini`/`.inc` payloads zero-copy into a `ConstructFile`, invokes `mutator(doc)`, and serialises with optional `IniFormatOptions`.
* **`StrAstStage(mutator, format_options=None)`**: Parses matching `.str` payloads zero-copy into a `StrDocument`, invokes `mutator(doc)`, and serialises with optional `StrFormatOptions`.
* **`FormatConfigStage(options=None, str_options=None, extensions=(".ini", ".inc", ".str"))`**: Parses matching `.ini`, `.inc`, or `.str` payloads zero-copy and serialises them with `options` / `str_options`.
* **`LuaAstStage(mutator, format_options=None, allow_ini_comments=False, dialect="4.0")`**: Parses matching `.lua` payloads zero-copy into a `LuaDocument`, invokes `mutator(doc)`, and serialises with optional `LuaFormatOptions` (emitting `LuaScriptWarning` on fallback).
* **`LuaFormatStage(options=None, minify=False, allow_ini_comments=False, dialect="4.0")`**: Formats or minifies (`minify=True`) matching `.lua` entries preserving source encoding and line endings; falls back verbatim with `LuaScriptWarning` on malformed Lua in non-strict mode.
* **`LuaValidateStage(allow_ini_comments=False, dialect="4.0", lint_options=None, fail_on_error=True, fail_on_warning=False, diagnostics=None)`**: Pass-through validator/linter returning entry bytes unchanged when clean, optionally collecting `(entry_name, LuaDiagnostic)` pairs into `diagnostics`, and raising `LuaParseError` on disallowed errors or warnings.
* **`MapStage(mutator=None, compressed=None, max_bytes=None)`**: Parses matching `.map` payloads zero-copy into a `MapFile`, runs optional `mutator`, and preserves the original input bytes verbatim on no-op (when `mutator` is `None` or leaves `CkMp` bytes unchanged and target compression matches `was_compressed`).

---

## One-Shot Runner

### `transform_archive(...) -> TransformResult`
```python
def transform_archive(
    source: str | os.PathLike[str] | BigArchive | BigOverlay,
    output_file: str | os.PathLike[str] | None = None,
    *,
    transforms: Mapping[str, Callable[[ConstructFile], None]] | None = None,
    stages: Sequence[EntryStage] | None = None,
    filter_pattern: str | None = None,
    format_options: IniFormatOptions | None = None,
    str_format_options: StrFormatOptions | None = None,
    lua_format_options: LuaFormatOptions | None = None,
    strict: bool = False,
    patch_only: bool = False,
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
) -> TransformResult
```

Executes an archive-to-AST transformation pipeline in a single call:
1. Applies any per-entry `transforms` (`{entry_name: mutator_fn}`) via `edit_ini()`.
2. Applies `stages` in order (scoped by `filter_pattern or "*"`). If `stages` is omitted and `filter_pattern`, `format_options`, `str_format_options`, or `lua_format_options` (without `transforms`) is provided, runs `format_entries()`.
3. Writes atomically to `output_file` when provided, or returns serialised bytes in `TransformResult.output_bytes` when `output_file` is `None`.

```python
from lotm.ini import IniFormatOptions
from lotm.pipeline import FormatConfigStage, IniAstStage, transform_archive

def buff_all_weapons(doc) -> None:
    for weapon in doc.find_all("Weapon"):
        weapon.set_value("AttackRange", "250")

result = transform_archive(
    "01_ini.big",
    output_file="02_range_patch.big",
    stages=[
        IniAstStage(mutator=buff_all_weapons, extensions=(".ini",)),
        FormatConfigStage(options=IniFormatOptions.canonical()),
    ],
    filter_pattern="data/ini/*.ini",
    strict=True,
    patch_only=True,
)
print(result.modified_entries)
```
