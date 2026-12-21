# Lord-of-the-Mods
# `lotm.big` — EA BIG4 Archive API

[← Back to Python API Reference](../python-api.md) | [BIG4 Format Specification](../big4-format.md)

The `lotm.big` package provides native C++20 packing, extraction, in-memory asset access, byte-level diffing, delta patch generation, and SAGE load-order overlay emulation for `.big` archives.

## Public Exports & Exceptions

* **Functions:** `pack`, `pack_to_memory`, `unpack`, `find_overwrites`, `diff`, `create_patch`, `create_patch_to_memory`, `load_overlay`
* **Native Classes:** `BigArchive`, `BigEntry`, `BigOverwriteEntry`, `BigPacker`, `BigDiff`, `BigDiffModifiedEntry`, `BigDiffResult`, `BigOverlay`, `BigOverlayEntry`, `ProgressReport`
* **Exceptions:** `BigArchiveError` (`RuntimeError`), `BigFormatError(BigArchiveError)`, `BigSecurityError(BigArchiveError)`, `BigEntryNotFoundError(BigArchiveError, KeyError)`, `BigCancelledError(BigArchiveError)`

---

## Progress Telemetry & Cancellation

### `ProgressReport`
Immutable telemetry object delivered to `progress_callback` during packing, extraction, comparison, and delta patch generation:
* **`entry_name: str`** — Internal archive path of the active entry.
* **`bytes_transferred: int`** — Bytes processed for the active entry so far.
* **`file_size: int`** — Total uncompressed byte size of the active entry.
* **`total_bytes_transferred: int`** — Cumulative payload bytes processed across the operation.
* **`total_archive_size: int`** — Total payload bytes scheduled for the operation.

Returning `False` from `progress_callback` cooperatively cancels the operation, raises `BigCancelledError` (a `BigArchiveError` subclass), and triggers RAII cleanup of partial or temporary files. Returning `True` or `None` continues execution. *(Note: `stream_entry()` continues stopping early without raising when `chunk_callback` returns `False`.)*

---

## Packing Archives

### `pack(source_dir, output_file, progress_callback=None) -> None`
```python
def pack(
    source_dir: str | os.PathLike[str],
    output_file: str | os.PathLike[str],
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
) -> None
```
Packs a directory tree into a SAGE-compliant EA BIG4 archive atomically via a temporary sibling file (`.lotm_tmp`), normalising separators to `\`, sorting the index table in case-sensitive ASCII order, and writing the EA `L219` padding block.

* **`source_dir`**: Directory containing files to pack.
* **`output_file`**: Destination `.big` file path.
* **`progress_callback`**: Optional telemetry/cancellation callback.
* **Raises**:
  * `NotADirectoryError`: `source_dir` does not exist or is not a directory.
  * `FileNotFoundError`: Parent directory of `output_file` does not exist.
  * `ValueError`: `output_file` resides inside `source_dir` (self-inclusion) or duplicate case-insensitive entry paths exist.
  * `BigFormatError`: Single file or total archive size exceeds the 4 GiB (32-bit) BIG4 limit.
  * `BigArchiveError`: Disk I/O failure or cancellation via `progress_callback`.

```python
from pathlib import Path
from lotm.big import pack, BigFormatError, BigArchiveError

try:
    pack(Path("mod_workspace/data"), Path("build/my_mod.big"))
except ValueError as err:
    print(f"Configuration error: {err}")
except (BigFormatError, BigArchiveError) as err:
    print(f"Native packing failed: {err}")
```

### `pack_to_memory(source, progress_callback=None) -> bytes`
```python
def pack_to_memory(
    source: str | os.PathLike[str] | Mapping[str, Buffer] | Iterable[tuple[str, Buffer]],
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
) -> bytes
```
Packs either a directory on disk or an in-memory mapping/iterable of `(archive_path, payload_buffer)` records directly into a contiguous BIG4 `bytes` object using zero-copy Buffer Protocol pinning (`bytes`, `bytearray`, `memoryview`).

* **Raises**: `NotADirectoryError` (missing directory path), `ValueError` (empty, unsafe, or case-insensitively duplicate paths), `BigFormatError` (4 GiB limit), `BigArchiveError` (I/O failure or cancellation).

```python
from lotm.big import pack_to_memory

virtual_mod = {
    "data/weapon.ini": b"Damage=50",
    "readme.txt": b"Mod v1.0",
}
archive_bytes = pack_to_memory(virtual_mod)
```

---

## Unpacking Archives

### `unpack(big_path, output_dir, filter_pattern=None, progress_callback=None, create_directories=True, safe_mode=False) -> list[BigEntry]`
```python
def unpack(
    big_path: str | os.PathLike[str],
    output_dir: str | os.PathLike[str],
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
    create_directories: bool = True,
    safe_mode: bool = False,
) -> list[BigEntry]
```
Extracts entries from a BIG4 archive into `output_dir` after pre-flight bounds, Zip-Slip, symlink, NTFS device/ADS, and 20x Zip-Bomb amplification validation.

* **`big_path`**: Source `.big` archive file path.
* **`output_dir`**: Target extraction directory.
* **`filter_pattern`**: Optional case-insensitive glob pattern (e.g., `"data/ini/*.ini"`) supporting `*` and `?`, or an explicit `Sequence[str]` of virtual entry paths (matched case-insensitively with normalised slashes; missing entries emit a `UserWarning` and are skipped, and `[]` matches nothing cleanly).
* **`progress_callback`**: Optional telemetry/cancellation callback.
* **`create_directories`**: Automatically creates `output_dir` when `True`; raises `FileNotFoundError` when `False` and `output_dir` is missing.
* **`safe_mode`**: When `True`, stages all extracted files into a hidden same-volume temporary directory (`.lotm_stg_*`) and commits them transactionally with backup-and-rollback on cancellation or mid-commit I/O errors. Leaves `output_dir` untouched on failure (requires temporary free disk space on the target volume equal to the extracted batch size).
* **Returns**: `list[BigEntry]` metadata records for the extracted entries.
* **Raises**: `FileNotFoundError`, `ValueError`, `BigFormatError`, `BigSecurityError`, `BigCancelledError`, `BigArchiveError`.

```python
from pathlib import Path
from lotm.big import unpack, BigSecurityError, BigFormatError

try:
    entries = unpack(Path("downloaded_mod.big"), Path("extracted/"), filter_pattern="*.ini")
    print(f"Extracted {len(entries)} INI files.")
except BigSecurityError as err:
    print(f"Security violation aborted extraction: {err}")
except BigFormatError as err:
    print(f"Corrupted BIG4 archive: {err}")
```

### `find_overwrites(big_archive, output_dir, filter_pattern=None) -> list[BigOverwriteEntry]`
```python
def find_overwrites(
    big_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    output_dir: str | os.PathLike[str],
    filter_pattern: str | Sequence[str] | None = None,
) -> list[BigOverwriteEntry]
```
Scans `output_dir` for existing files or directories that would collide with incoming archive or overlay entries, running the same glob or exact-sequence filtering and path-security validation as `unpack()`. Returns `[]` if `output_dir` does not yet exist.

```python
from lotm.big import find_overwrites, unpack

collisions = find_overwrites("downloaded_mod.big", "extracted/", filter_pattern="*.ini")
for ow in collisions:
    print(f"{ow.name}: {ow.existing_size} B -> {ow.size} B (dir={ow.is_directory})")

unpack("downloaded_mod.big", "extracted/", filter_pattern="*.ini", safe_mode=True)
```

---

## `BigArchive`, `BigEntry`, `BigPacker`, `BigOverwriteEntry`

### `BigEntry`
Immutable value-semantic metadata record (`__eq__`, `__lt__`, `__hash__`) exposing:
* **`name: str`** — Internal archive entry path.
* **`offset: int`** — Absolute byte offset of the payload in the archive.
* **`size: int`** — Uncompressed payload size in bytes.

### `BigArchive`
Object-oriented reader and extractor supporting the context manager protocol (`with BigArchive(path) as arc:`).

* **`BigArchive(file_path: str | os.PathLike[str])`**: Opens and parses the archive header and index table.
* **Properties & Lifecycle**:
  * `.file_path -> Path`: Bound archive file path on disk.
  * `.closed -> bool`: `True` once closed.
  * `.close() -> None`: Releases the in-memory index and marks the handle closed.
* **Methods**:
  * `get_entries(filter_pattern: str | Sequence[str] | None = "") -> list[BigEntry]`: Returns indexed entries, optionally filtered by glob pattern or exact path sequence.
  * `resolve(entry_name: str) -> BigEntry`: $O(1)$ case-insensitive metadata lookup with slash normalisation (raises `BigEntryNotFoundError` if absent).
  * `read_entry(entry: str | BigEntry, max_bytes: int | None = None, *, offset: int = 0) -> bytes`: Reads a single entry directly into memory as `bytes` (Buffer Protocol compatible) while releasing the GIL. Validates `0 <= offset <= entry.size` (`ValueError` otherwise) and full entry payload bounds (`BigFormatError`), reading `min(entry.size - offset, max_bytes)` bytes (or all remaining bytes when `max_bytes` is `None`) so large entries can be paginated without materialising them in RAM. Raises `ValueError` if `max_bytes < 0` and emits a `UserWarning` returning `b""` when `max_bytes == 0` (reading at `offset == entry.size` returns `b""` cleanly without warning).
  * `extract_entry_to_file(entry_name: str | BigEntry, destination_file: str | os.PathLike[str], *, progress_callback=None, atomic: bool = True) -> int`: Streams a single entry directly to `destination_file` in up to 1 MiB chunks while releasing the GIL and returns the byte count written. When `atomic=True`, writes to a sibling `.lotm_tmp` file and commits atomically via Win32 `MoveFileExW(..., MOVEFILE_REPLACE_EXISTING)`, removing the temp file and leaving any pre-existing destination intact on `BigCancelledError` or I/O failure. Rejects self-overwrite of the open source archive (`ValueError`), symlink destinations (`BigSecurityError`), directory targets, and missing parent directories (`ValueError`).
  * `stream_entry(entry: str | BigEntry, chunk_callback: Callable[[memoryview], bool | None]) -> None`: Streams an entry payload in up to 1 MiB zero-copy `memoryview` chunks (released automatically after each callback return) without materialising the entire asset in RAM; returning `False` stops streaming early without throwing.
  * `find_overwrites(output_dir, filter_pattern="") -> list[BigOverwriteEntry]`: Scans `output_dir` for existing file or directory collisions while releasing the GIL.
  * `extract_all(output_dir, progress_callback=None, filter_pattern="", create_directories=True, safe_mode=False) -> None`: Low-level native extraction routine used by `unpack()`.

```python
from lotm.big import BigArchive, BigArchiveError

try:
    with BigArchive("downloaded_mod.big") as arc:
        meta = arc.resolve("data/ini/weapon.ini")
        raw_ini = arc.read_entry(meta)

        def _consume_chunk(chunk: memoryview) -> bool:
            return True

        arc.stream_entry("data/movies/intro.vp6", _consume_chunk)
except BigArchiveError as err:
    print(f"Archive operation failed: {err}")
```

### `BigPacker`
Low-level native packing class exposing static methods:
* `BigPacker.pack_from_directory(source_dir, output_file, progress_callback=None)`
* `BigPacker.pack_from_sources(sources, output_file, progress_callback=None)`: Constant-memory 1 MiB chunk-streaming repacker accepting a sequence of `(entry_name, buffer)` in-memory zero-copy tuples and `(entry_name, archive_path, offset, size)` on-disk `.big` byte-range tuples, writing atomically via `AtomicArchiveWriter` while rejecting self-overwrite of any referenced source archive.
* `BigPacker.pack_to_memory(source, progress_callback=None)` (accepting a directory path or `Sequence[tuple[str, Buffer]]`).

### `BigOverwriteEntry`
Immutable value-semantic collision record (`__eq__`, `__lt__`, `__hash__`) returned by `find_overwrites()`:
* **`entry: BigEntry`** — Incoming archive entry metadata record.
* **`target_path: Path`** — Canonical destination path on disk.
* **`existing_size: int`** — Size in bytes of the existing on-disk file (`0` when `is_directory` is `True`).
* **`is_directory: bool`** — `True` if an existing directory occupies `target_path`.
* **Convenience Properties**: `.name`, `.size`, `.offset` (forwarded from `.entry`).

---

## Archive Comparison & Delta Patching

### `BigDiffModifiedEntry`
Immutable value-semantic record (`__eq__`, `__lt__`, `__hash__`) stored in `BigDiffResult.modified`:
* **`base_entry: BigEntry`** — Baseline entry metadata record.
* **`target_entry: BigEntry`** — Target entry metadata record.
* **`size_delta: int`** — Signed byte delta (`target_entry.size - base_entry.size`).
* **Convenience Properties**: `.name`, `.size`, `.offset` (forwarded from `.target_entry`).

### `diff(base_archive, target_archive, filter_pattern=None, progress_callback=None) -> BigDiffResult`
```python
def diff(
    base_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    target_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
) -> BigDiffResult
```
Compares two archives or overlays structurally and byte-by-byte (supporting any mix of file paths, `BigArchive`, and `BigOverlay` handles). Returns a `BigDiffResult` exposing `.added`, `.removed`, `.unchanged` (`list[BigEntry]`), `.modified` (`list[BigDiffModifiedEntry]`), and `.has_differences` (`bool`). Returning `False` from `progress_callback` raises `BigCancelledError`.

### `create_patch(base_archive, target_archive, output_file, filter_pattern=None, progress_callback=None) -> None`
```python
def create_patch(
    base_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    target_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    output_file: str | os.PathLike[str],
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
) -> None
```
Writes a minimal standalone delta patch `.big` archive containing only entries that were added or modified in `target_archive`. Forwards `progress_callback` through both the comparison scan and final packing phases (supporting cooperative `BigCancelledError` cancellation in either phase). Rejects overwriting any input or mounted overlay archive (`ValueError`).

### `create_patch_to_memory(base_archive, target_archive, filter_pattern=None, progress_callback=None) -> bytes`
```python
def create_patch_to_memory(
    base_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    target_archive: str | os.PathLike[str] | BigArchive | BigOverlay,
    filter_pattern: str | Sequence[str] | None = None,
    progress_callback: Callable[[ProgressReport], bool | None] | None = None,
) -> bytes
```
In-memory counterpart to `create_patch()`, forwarding `progress_callback` across both comparison and packing phases and returning the serialised delta patch as `bytes`.

### `BigDiff`
Low-level native comparison class exposing static overloads `BigDiff.compare(...)`, `BigDiff.create_patch(...)`, and `BigDiff.create_patch_to_memory(...)` for filesystem path pairs and all `BigArchive` / `BigOverlay` combinations.

---

## Load-Order Overlay Emulation

### `load_overlay(source) -> BigOverlay`
```python
def load_overlay(
    source: str | os.PathLike[str] | Iterable[str | os.PathLike[str]],
) -> BigOverlay
```
Constructs a SAGE engine "last-wins" virtual file tree from either a directory (mounting all `.big` files in alphabetical order) or an explicit iterable of `.big` file paths. Raises `NotADirectoryError` for an invalid directory path and `FileNotFoundError` for any missing archive file.

### `BigOverlay` & `BigOverlayEntry`
`BigOverlay` supports context management (`with load_overlay(...) as overlay:`), incremental mounting, and asset reading:
* **Factories & Mounting**: `BigOverlay()`, `BigOverlay.from_directory(dir_path)`, `BigOverlay.from_archives(archive_paths)`, `.mount(archive_path)`.
* **Properties & Lifecycle**: `.mounted_archives -> list[Path]`, `.closed -> bool`, `.close() -> None`.
* **Lookup, Extraction & I/O**:
  * `get_entries(filter_pattern: str | Sequence[str] | None = "") -> list[BigOverlayEntry]`: Returns deduplicated effective entries sorted alphabetically.
  * `resolve(entry_name: str) -> BigOverlayEntry`: Resolves the winning entry record (raises `BigEntryNotFoundError` if absent).
  * `resolve_all(entry_name: str) -> list[BigOverlayEntry]`: Returns the full load-order override chain (oldest/base archive first, newest/winning archive last; raises `BigEntryNotFoundError` if absent).
  * `find_overwrites(output_dir, filter_pattern="") -> list[BigOverwriteEntry]`: Scans `output_dir` for existing file or directory collisions across winning overlay entries.
  * `extract_all(output_dir, progress_callback=None, filter_pattern="", create_directories=True, safe_mode=False) -> None`: Extracts winning overlay entries across mounted archives with optional transactional `safe_mode` rollback and `BigCancelledError` cancellation.
  * `read_entry(entry_name: str, max_bytes: int | None = None, *, offset: int = 0) -> bytes`: Reads the winning payload (or bounded slice starting at `offset`) into memory.
  * `extract_entry_to_file(entry_name: str, destination_file: str | os.PathLike[str], *, progress_callback=None, atomic: bool = True) -> int`: Streams the effective winning overlay entry directly to `destination_file` (atomically via sibling `.lotm_tmp` when `atomic=True`) and returns bytes written, rejecting self-overwrite of any mounted archive (`ValueError`).
  * `stream_entry(entry_name: str, chunk_callback: Callable[[memoryview], bool | None]) -> None`: Streams the winning payload in chunks.

Each `BigOverlayEntry` supports value semantics (`__eq__`, `__lt__`, `__hash__`) and exposes `.entry` (`BigEntry`), `.source_archive` (`Path`), `.override_count` (`int`), `.name`, `.size`, and `.offset`.

```python
from lotm.big import load_overlay

with load_overlay(["01_base.big", "02_patch.big", "03_mod.big"]) as overlay:
    resolved = overlay.resolve("data/ini/weapon.ini")
    print(f"Winning archive: {resolved.source_archive.name} (overrides={resolved.override_count})")
    weapon_bytes = overlay.read_entry("data/ini/weapon.ini")
```
