# Lord-of-the-Mods
# `lotm.game_ui` — SAGE `.apt` / `.const` UI String Extraction API

[← Back to Python API Reference](../python-api.md) | [`lotm.strings`](strings.md) | [`lotm.workspace`](workspace.md)

The `lotm.game_ui` package provides bounded, zero-dependency string and `CATEGORY:Identifier` localisation key extraction for EA SAGE engine `.apt` and `.const` UI files. It is intentionally scoped strictly to read-only string extraction and has zero imports of sibling `lotm` domains so `lotm.workspace` can consume it acyclically.

## Constants, Limits & Exceptions

* **`SUPPORTED_EXTENSIONS`**: Tuple of supported UI file extensions (`(".apt", ".const")`).
* **`MAX_UI_FILE_SIZE`**: Default maximum payload size (`64 * 1024 * 1024`, i.e., 64 MiB).
* **`CONST_MAGIC`**: Structured `.const` file header magic (`b"Apt constant file\x1a"`).
* **`APT_MAGIC_PREFIX`**: `.apt` file header prefix (`b"Apt Data:"`), skipped during ASCII string scanning so header version markers (e.g., `Apt Data:74`) do not yield false-positive `Data:74` keys.
* **`SourceKind`**: `Literal["const_pool", "string_scan"]` type alias.
* **Exception Hierarchy** (all inherit from `GameUiError(RuntimeError)`):
  * **`GameUiError`**: Base exception for all `lotm.game_ui` operations.
  * **`GameUiIoError`**: Raised when a `.apt` or `.const` path does not exist, is not a regular file (`stat.S_ISREG`), or cannot be read.
  * **`GameUiSecurityError`**: Raised when a payload or file exceeds `max_bytes` / `MAX_UI_FILE_SIZE` or triggers constant-pool overlapping-pointer amplification bounds (capped at $4\times$ payload size in linear time).

---

## Data Records

### `AptStringReference`
Immutable dataclass representing a localisation key discovered inside a `.apt` or `.const` file:
* **`key: str`** — Matched `CATEGORY:Identifier` localisation key as written.
* **`category: str`** — Category prefix before `:` (e.g., `"APT"`, `"GUI"`, `"OBJECT"`).
* **`identifier: str`** — Localisation identifier following `:`.
* **`offset: int`** — 0-based byte offset of the enclosing string within the payload.
* **`source_text: str`** — Full decoded UI string containing the key (e.g., `"$APT:PlayGame"`).
* **`source_kind: SourceKind`** — `"const_pool"` for structured `.const` constant tables or `"string_scan"` for bounded printable-ASCII scans (`.apt` or headerless/corrupt blobs).

---

## Extraction Functions

### `extract_apt_strings(data, *, max_bytes=None) -> list[tuple[int, str]]`
```python
def extract_apt_strings(
    data: Buffer,
    *,
    max_bytes: int | None = None,
) -> list[tuple[int, str]]
```
Extracts ordered `(byte_offset, text)` pairs from a `.apt` or `.const` `Buffer` (`bytes`, `bytearray`, `memoryview`). Structured `.const` files starting with `CONST_MAGIC` are decoded from their 8-byte `(type, value)` constant pool table with offset deduplication and linear-time amplification bounds; `.apt` files and malformed/headerless blobs fall back to printable-ASCII scanning.

### `extract_apt_strings_from_file(path, *, max_bytes=None) -> list[tuple[int, str]]`
Opens `path` directly, validates `stat.S_ISREG`, reads at most `limit + 1` bytes (preventing TOCTOU over-allocation), and delegates to `extract_apt_strings()`.

### `extract_apt_str_keys(data, *, categories=None, max_bytes=None) -> list[AptStringReference]`
```python
def extract_apt_str_keys(
    data: Buffer,
    *,
    categories: Collection[str] | None = None,
    max_bytes: int | None = None,
) -> list[AptStringReference]
```
Extracts `CATEGORY:Identifier` localisation key references from raw `.apt` or `.const` bytes while excluding URL schemes (`://`), Windows drive paths (`C:\`), and chained colons (`A:B:C`, `FOO:BAR.:BAZ`).
* When `categories` is provided, matches only keys whose category appears in `categories` (case-insensitively).
* When `categories` is `None`, matches any well-formed key with `len(category) >= 2`.

### `extract_apt_str_keys_from_file(path, *, categories=None, max_bytes=None) -> list[AptStringReference]`
File-backed counterpart to `extract_apt_str_keys()` with bounded descriptor reads.

```python
from lotm.game_ui import extract_apt_str_keys_from_file

refs = extract_apt_str_keys_from_file(
    "data/apt/mainmenu.const",
    categories=("APT", "GUI", "OBJECT"),
)
for ref in refs:
    print(f"0x{ref.offset:x} [{ref.source_kind}]: {ref.key}")
```

