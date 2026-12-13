# Lord-of-the-Mods
# Python API Reference

The `lotm` package provides programmatic access to high-performance C++20 and Python modding utilities for EA *The Battle for Middle-earth* (SAGE Engine) games, designed for automation scripts, CLI workflows, and GUI tools.

## Installation

Install the pre-compiled library via pip:

```cmd
pip install lord-of-the-mods
```

Verify the installed version and available domain submodules:

```python
import lotm

print(lotm.__version__)
print(lotm.__all__)  # ['__version__', 'big', 'ini', 'lua', 'pipeline', 'strings', 'workspace']
```

---

## Domain API Modules

| Submodule | Reference | Scope |
|---|---|---|
| `lotm.big` | [BIG4 Archive API](api/big.md) | Packing, unpacking, in-memory reading/streaming, overwrite scanning, transactional `safe_mode`, archive diffing, delta patching, and SAGE load-order overlays. |
| `lotm.ini` | [INI / INC Configuration API](api/ini.md) | Lossless `.ini` and `.inc` AST parsing, `DelimiterGroup` schemas, `IniFormatOptions` formatting (with opt-in `format_scripts`), encoding preservation, validation (with default-on `BeginScript` Lua validation) and repair, `#include` sandboxing, fluent queries/mutations, and `lotm ini check/fix/inspect` CLI. |
| `lotm.lua` | [SAGE Lua 4.0 API](api/lua.md) | Native C++20 Lua 4.0 (extensible dialect) lexer, structural parser, strict dialect-compatibility validator, static SAGE API linter, deterministic formatter, minifier, byte-offset refactoring, and `lotm lua check/fix/inspect` CLI. |
| `lotm.strings` | [STR Localization API](api/strings.md) | Flexible `<Category>:<Identifier>` `.str` AST parsing, wildcard queries, pointer-identity removal, `StrFormatOptions` formatting, encoding preservation, diff checking, and diagnostics. |
| `lotm.pipeline` | [Archive-to-AST Pipeline API](api/pipeline.md) | Zero-copy `ArchiveEditor` sessions (`.ini`, `.inc`, `.str`, `.lua`) with interactive dirty tracking and encoding preservation, pluggable `EntryStage` transformations, and one-shot `transform_archive()` repacking or delta patching. |
| `lotm.workspace` | [Workspace Indexing & Diagnostics API](api/workspace.md) | Cross-file disk and `BigOverlay` indexing (`.ini`, `.inc`, `.str`, `.lua`), `#include`/`#define` graphs, construct and `.str` usage tracing, Lua call-site/sub-object extraction, and patch-aware + script cross-reference diagnostics. |

---

## Shared Conventions

### Filesystem vs. Virtual Archive Paths
* **Filesystem paths (`str | os.PathLike[str]`)**: Used for on-disk `.big` archives, source/output directories, and standalone configuration or localization files.
* **Virtual archive entry paths (`str`)**: Internal `.big` entry paths use `str`. Lookups in `BigArchive`, `BigOverlay`, `ArchiveEditor`, and `WorkspaceSource` match case-insensitively with slash normalization, while EA BIG4 serialization normalizes separators to Windows backslashes (`\`).

### Zero-Copy Buffer Protocol & Thread Safety
* Native C++ bindings (`lotm._core`) accept Python Buffer Protocol objects (`bytes`, `bytearray`, `memoryview`) directly without intermediate copies in `pack_to_memory()`, `parse_ini()`, `format_ini()`, `check_ini_format()`, `repair_ini()`, `validate_ini()`, `inspect_ini()`, `recognize_structure()`, `parse_lua()`, `format_lua()`, `check_lua_format()`, `inspect_lua()`, `parse_str()`, `format_str()`, `check_str_format()`, and `inspect_str()`.
* Heavy native I/O, parsing, and serialization release the Python GIL (`nb::gil_scoped_release`), enabling concurrent multi-threaded execution from caller-managed thread pools.
* Core archive and overlay objects are intentionally lock-free; callers are responsible for keeping handles open until worker operations finish.

### Deterministic Resource Lifecycles
* `BigArchive`, `BigOverlay`, `ArchiveEditor`, and `WorkspaceSource` implement the Python context manager protocol (`with ... as handle:`) as well as `.close()` and `.closed`.
* Accessing a closed handle raises `lotm.big.BigArchiveError`.

### Exception Hierarchy
* **`lotm.big.BigArchiveError`** (`RuntimeError` subclass): Base exception for archive I/O failures, missing entries, closed handles, and cooperative cancellation.
  * **`lotm.big.BigFormatError`**: Malformed BIG4 headers, truncated indices, out-of-bounds offsets, or 4 GiB (32-bit) size overflows.
  * **`lotm.big.BigSecurityError`**: Zip-Slip traversals, directory symlinks, reserved Windows DOS device names, NTFS Alternate Data Streams (`:`), extended Win32 prefixes, drive-relative paths, reserved `.lotm_stg_` prefixes, or Zip-Bomb amplification limits.
  * **`lotm.big.BigEntryNotFoundError`** (`BigArchiveError` and `KeyError` subclass): Requested virtual entry path does not exist in a `BigArchive` or `BigOverlay`.
  * **`lotm.big.BigCancelledError`** (`BigArchiveError` subclass): Cooperative cancellation triggered when `progress_callback` returns `False` during packing, extraction, comparison, or patch generation.
* **`lotm.ini.IniError`** (`ValueError` subclass): Base exception for `.ini`/`.inc` configuration operations.
  * **`lotm.ini.IniParseError`**: Invalid `.ini`/`.inc` extension, strict delimiter/nesting/EOF mismatches, invalid `start_level`/`active_group`, or missing `#include` targets.
  * **`lotm.ini.IniIoError`**: Missing, unreadable, or locked `.ini`/`.inc` files on disk.
  * **`lotm.ini.IniSecurityError`**: Files exceeding `MAX_INI_FILE_SIZE` (64 MiB), `MAX_INI_DEPTH` (16), `#include` virtual-root escapes, or 32-bit SAGE block/identifier buffer limits.
  * **`lotm.ini.IniAmbiguousMatchError`**: Raised by `find_block()` when multiple blocks match a query.
* **`lotm.lua.LuaError`** (`ValueError` subclass): Base exception for `.lua` and embedded `BeginScript` operations.
  * **`lotm.lua.LuaParseError`**: Invalid `.lua` extension, unknown dialect version, invalid refactoring identifier, strict lexical/structural/dialect-compatibility errors, or `minify_lua()` on malformed scripts.
  * **`lotm.lua.LuaIoError`**: Missing, unreadable, or locked `.lua` files on disk.
  * **`lotm.lua.LuaSecurityError`**: Inputs exceeding `MAX_LUA_SCRIPT_SIZE` (64 MiB) or `MAX_LUA_DEPTH` (32).
  * **`lotm.lua.LuaScriptWarning`** (`UserWarning` subclass, re-exported on `lotm.ini`): Emitted when formatting/minifying malformed Lua in non-strict mode falls back verbatim.
* **`lotm.strings.StrError`** (`ValueError` subclass): Base exception for `.str` localization operations.
  * **`lotm.strings.StrParseError`**: Invalid `.str` extension or strict syntax/nesting errors (unclosed entries, missing identifiers, stray `End`, orphaned statements).
  * **`lotm.strings.StrIoError`**: Missing, unreadable, or locked `.str` files on disk.
  * **`lotm.strings.StrSecurityError`**: Files exceeding `MAX_STR_FILE_SIZE` (64 MiB) or 32-bit SAGE category/identifier buffer limits.
  * **`lotm.strings.StrAmbiguousMatchError`**: Raised by `StrDocument.find_entry()` when multiple entries match a query.

### Logging
`lotm` attaches a `logging.NullHandler()` to the `"lotm"` logger hierarchy so library usage never pollutes host application output. Configure the `"lotm"` logger in your application if you want diagnostic `INFO`/`DEBUG` telemetry.

---

## End-to-End Quick Start

```python
from lotm.ini import IniFormatOptions
from lotm.pipeline import ArchiveEditor
from lotm.strings import StrFormatOptions
from lotm.workspace import analyze_workspace

# 1. Inspect a load-order stack for missing references, duplicates, and overrides
report = analyze_workspace(["01_base.big", "02_mod.big"])
print(f"Total diagnostics: {report.total_issues}")

# 2. Mutate INI and STR ASTs zero-copy from an archive and emit a standalone delta patch
with ArchiveEditor("02_mod.big") as editor:
    doc = editor.open_ini("data/ini/weapon.ini", strict=True)
    sword = doc.find_block("Weapon", "GondorSword")
    if sword is not None:
        sword.set_value("Damage", "120")
    editor.edit_str(
        "lang/lotr.str",
        lambda str_doc: str_doc.set_text("OBJECT:GondorSword", "Forged Gondor Sword"),
        format_options=StrFormatOptions.canonical(),
    )
    editor.format_entries("*.ini", options=IniFormatOptions.canonical())
    editor.save_patch("03_balance_patch.big")
```

---

## Related Documentation
* [Command-Line Interface (CLI)](cli.md)
* [SAGE Lua Support User Guide](lua-support.md)
* [SAGE Engine Behavior & Invariants](sage-engine.md)
* [BIG4 Archive Format Specification](big4-format.md)
* [INI Parser & AST Architecture](ini-parser.md)
* [Roadmap](ROADMAP.md)
