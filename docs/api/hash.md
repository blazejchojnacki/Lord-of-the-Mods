# Lord-of-the-Mods
# `lotm.hash` — Native XXH3-64 Hashing API

[← Back to Python API Reference](../python-api.md)

The `lotm.hash` package exposes native C++20 XXH3-64 buffer, sequential streaming file, and incremental hashing backed by vendored `xxHash` v0.8.3 (`third_party/xxhash/xxhash.h`, BSD-2-Clause `third_party/xxhash/LICENSE`). `XXH_INLINE_ALL` is compiled strictly inside `src/core/hash.cpp`; `lotm.hash` imports only the Python standard library and `lotm._core`.

## Constants & Exceptions

* **`DEFAULT_HASH_CHUNK_SIZE`**: Default sequential file read buffer size (`4_194_304` bytes, 4 MiB).
* **`MAX_HASH_CHUNK_SIZE`**: Maximum permitted `chunk_size` for `xxh3_64_file()` (`67_108_864` bytes, 64 MiB).
* **`HashCancelledError`** (`RuntimeError` subclass): Raised by `xxh3_64_file()` when `is_cancelled()` returns a truthy value before or during streaming.

---

## Functions

### `xxh3_64_bytes(data) -> str`
```python
def xxh3_64_bytes(data: Buffer) -> str
```
Computes the unseeded 64-bit XXH3 digest of any contiguous Python Buffer Protocol object (`bytes`, `bytearray`, `memoryview`) while releasing the GIL.

* **Returns**: 16-character lowercase hexadecimal digest string.
* **Raises**: `TypeError` if `data` does not implement the Buffer Protocol; `BufferError` if `data` is non-contiguous (e.g., a strided `memoryview` slice).

```python
from lotm.hash import xxh3_64_bytes

assert xxh3_64_bytes(b"") == "2d06800538d394c2"
assert xxh3_64_bytes(b"hello world") == "d447b1ea40e6988b"
```

### `xxh3_64_file(path, *, chunk_size=DEFAULT_HASH_CHUNK_SIZE, on_progress=None, is_cancelled=None) -> str`
```python
def xxh3_64_file(
    path: str | os.PathLike[str],
    *,
    chunk_size: int = DEFAULT_HASH_CHUNK_SIZE,
    on_progress: Callable[[int, int], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
) -> str
```
Streams a file sequentially through Win32 `CreateFileW(..., GENERIC_READ, FILE_SHARE_READ, ..., OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_SEQUENTIAL_SCAN, ...)` (avoiding memory mapping) while releasing the GIL during I/O. Relative and long paths are normalized via dynamic-buffer `GetFullPathNameW` before applying `\\?\` or `\\?\UNC\` prefixes (existing `\\?\` and `\\.\` prefixes are preserved without double-prefixing).

* **`path`**: Target filesystem path (`str` or `os.PathLike[str]`).
* **`chunk_size`**: Sequential read buffer size in bytes (`1..MAX_HASH_CHUNK_SIZE`; booleans rejected with `TypeError`).
* **`on_progress`**: Optional callback invoked with `(bytes_read, total_bytes)` after each chunk read, and once with `(0, 0)` for 0-byte files.
* **`is_cancelled`**: Optional cooperative cancellation predicate checked before opening, before hashing 0-byte files, and before each chunk read. Exceptions raised inside either callback unwind verbatim through RAII handle/state guards.
* **Returns**: 16-character lowercase hexadecimal digest string.
* **Raises**:
  * `TypeError`: `chunk_size` is a `bool` or non-`int`, or a provided callback is not callable.
  * `ValueError`: `chunk_size` is outside `1..MAX_HASH_CHUNK_SIZE`, or `path` is empty or contains `\x00`.
  * `HashCancelledError`: `is_cancelled()` returned a truthy value.
  * `IsADirectoryError`: `path` refers to a directory (checked via `GetFileAttributesW` before `CreateFileW`).
  * `OSError`: Win32 open, size-query, or read failure, constructed via 4-arg `OSError(None, msg, filename, winerror)` so `.winerror` is preserved for `ERROR_FILE_NOT_FOUND` (2), `ERROR_SHARING_VIOLATION` (32), `ERROR_LOCK_VIOLATION` (33), and related codes.

```python
from lotm.hash import HashCancelledError, xxh3_64_file

def on_progress(bytes_read: int, total_bytes: int) -> None:
    print(f"{bytes_read}/{total_bytes} bytes")

try:
    digest = xxh3_64_file("data/ini.big", on_progress=on_progress)
except HashCancelledError:
    digest = None
```

---

## Incremental Streaming (`Xxh3_64Hasher`)

### `Xxh3_64Hasher(data=None)`
Stateful incremental XXH3-64 hasher for single-pass hash-on-copy transfers without buffering entire files in memory:

* **`Xxh3_64Hasher(data: Buffer | None = None)`**: Initializes a new hasher state, optionally feeding `data` immediately (`TypeError` for non-buffer, `BufferError` for non-contiguous buffer).
* **`update(data: Buffer) -> None`**: Pins `data` via the Buffer Protocol and feeds its bytes into the running state with the GIL released (`TypeError` for non-buffer, `BufferError` for non-contiguous buffer).
* **`digest() -> int`**: Returns the current unsigned 64-bit integer digest without mutating internal state.
* **`hexdigest() -> str`**: Returns the current 16-character lowercase hexadecimal digest without mutating internal state.
* **`reset() -> None`**: Resets the state back to the empty-input state.
* **`copy() -> Xxh3_64Hasher`**: Returns an independent clone of the current hasher state.

```python
from lotm.hash import Xxh3_64Hasher

hasher = Xxh3_64Hasher(b"hello")
snapshot = hasher.copy()
hasher.update(b" world")
assert hasher.hexdigest() == "d447b1ea40e6988b"
assert snapshot.hexdigest() != hasher.hexdigest()
```

*Note:* `from lotm import hash` shadows Python's built-in `hash()` in the caller's scope; prefer `import lotm.hash` or `from lotm.hash import xxh3_64_bytes, xxh3_64_file, Xxh3_64Hasher`.
