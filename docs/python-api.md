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
print(lotm.__all__)  # ['EncodeResult', 'EncodingError', '__version__', 'big', 'game_ui', 'hash', 'ini', 'lua', 'map', 'modstack', 'pipeline', 'strings', 'workspace']
```

---

## Domain API Modules

| Submodule | Reference | Scope |
|---|---|---|
| `lotm.big` | [BIG4 Archive API](api/big.md) | Packing, unpacking, in-memory offset/bounded reading & streaming, atomic single-entry extraction, overwrite scanning, transactional `safe_mode`, archive diffing, delta patching, and SAGE load-order overlays. |
| `lotm.game_ui` | [Game UI (`.apt`/`.const`) API](api/game_ui.md) | Bounded, zero-dependency `.apt` and `.const` constant-pool and ASCII string extraction for `CATEGORY:Identifier` `.str` localisation key discovery. |
| `lotm.hash` | [XXH3-64 Hashing API](api/hash.md) | Native C++20 `XXH3-64` buffer hashing (`xxh3_64_bytes`), sequential Win32 streaming file hashing (`xxh3_64_file`) with progress/cancellation and `.winerror` preservation, and incremental `Xxh3_64Hasher`. |
| `lotm.ini` | [INI / INC Configuration API](api/ini.md) | Lossless `.ini` and `.inc` AST parsing (with configurable `max_bytes`), structured `DelimiterGroup` schemas (`allowed_child_specs()`), `IniFormatOptions` formatting (with `format_scripts` and `preserve_trailing_newline`), encoding/line-ending fidelity (`to_bytes()` -> `EncodeResult`), validation/repair, `validate_move()`, leaf `.clone()`, atomic `.update()`, `#include` sandboxing, and `lotm ini check/fix/inspect` CLI. |
| `lotm.lua` | [SAGE Lua 4.0 API](api/lua.md) | Native C++20 Lua 4.0 (extensible dialect) lexer, structural parser (with `max_bytes`), strict dialect-compatibility validator, static SAGE API linter, deterministic formatter, minifier, byte-offset refactoring, encoding/line-ending fidelity (`to_bytes()` -> `EncodeResult`), and `lotm lua check/fix/inspect` CLI. |
| `lotm.map` | [SAGE `.map` & World Data API](api/map.md) | Native C++20 `EAR\0` RefPack codec, handle-free `CkMp` container, lossless binary `Dict` codec, fast-path reference extractor, world/script decoders and mutators, BFME2/BFME1 `MapBuilder`, terrain/minimap decoders, zero-dependency PNG/TGA exporters, diagnostics, and `lotm map check/fix/inspect` CLI. |
| `lotm.modstack` | [Transactional Mod Deployment API](api/modstack.md) | SQLite WAL-backed transactional `ModStack` engine (`enable`, `disable`, `reload`, `sync`, `verify`, `projected_files`, `recover`, `initiate_game`/`materialize_payloads`, `scan_library`, single global `set_development_mode`, revisions, `register_mod_from_directory`/`capture_installed_mod`, `diff_snapshots`/`diff_mod_manifests`), and the 19-subcommand `lotm modstack` CLI. |
| `lotm.strings` | [STR Localisation API](api/strings.md) | Flexible `<Category>:<Identifier>` `.str` AST parsing (with `max_bytes`), source line tracking, wildcard queries, pointer-identity removal, `StrFormatOptions` formatting (`preserve_trailing_newline`), encoding/line-ending fidelity (`to_bytes()` -> `EncodeResult`), `validate()` (`StrDiagnostic`), `find_duplicates()`, leaf `.clone()`, atomic `StrEntry.update()`, and diagnostics. |
| `lotm.pipeline` | [Archive-to-AST Pipeline API](api/pipeline.md) | Zero-copy `ArchiveEditor` sessions (`.ini`, `.inc`, `.str`, `.lua`, `.map`) with interactive dirty tracking and encoding/line-ending or compression preservation, acyclic one-shot archive openers (`open_ini_from_big`, `open_str_from_big`, `open_lua_from_big`, `open_map_from_big`), pluggable `EntryStage` transformations (incl. `MapStage`), and one-shot `transform_archive()` repacking or delta patching. |
| `lotm.workspace` | [Workspace Indexing & Diagnostics API](api/workspace.md) | Composite disk/archive and `BigOverlay` indexing (`.ini`, `.inc`, `.str`, `.lua`, `.apt`, `.const`, `.map`), `resolve_game_load_order()`, live `overrides` and incremental `update_entry()`, cooperative `progress_callback` cancellation, `#include`/`#define` graphs, exact-coordinate construct and `.str` usage tracing (including UI, `.map`, and opt-in binary scanning), and scoped patch-aware + script cross-reference diagnostics (`include_maps=True`). |

---

## Shared Conventions

### Filesystem vs. Virtual Archive Paths
* **Filesystem paths (`str | os.PathLike[str]`)**: Used for on-disk `.big` archives, source/output directories, and standalone configuration or localisation files.
* **Virtual archive entry paths (`str`)**: Internal `.big` entry paths use `str`. Lookups in `BigArchive`, `BigOverlay`, `ArchiveEditor`, and `WorkspaceSource` match case-insensitively with slash normalisation, while EA BIG4 serialisation normalises separators to Windows backslashes (`\`).

### Zero-Copy Buffer Protocol & Thread Safety
* Native C++ bindings (`lotm._core`) accept Python Buffer Protocol objects (`bytes`, `bytearray`, `memoryview`) directly without intermediate copies in `pack_to_memory()`, `xxh3_64_bytes()`, `Xxh3_64Hasher()`, `Xxh3_64Hasher.update()`, `parse_ini()`, `format_ini()`, `check_ini_format()`, `repair_ini()`, `validate_ini()`, `inspect_ini()`, `recognize_structure()`, `parse_lua()`, `format_lua()`, `check_lua_format()`, `inspect_lua()`, `parse_str()`, `format_str()`, `check_str_format()`, and `inspect_str()`.
* Heavy native I/O, parsing, and serialisation release the Python GIL (`nb::gil_scoped_release`), enabling concurrent multi-threaded execution from caller-managed thread pools.
* Core archive and overlay objects are intentionally lock-free; callers are responsible for keeping handles open until worker operations finish.

### Deterministic Resource Lifecycles
* `BigArchive`, `BigOverlay`, `ArchiveEditor`, `WorkspaceSource`, and `ModStack` implement the Python context manager protocol (`with ... as handle:`) as well as `.close()` and `.closed`.
* Accessing a closed `BigArchive`, `BigOverlay`, `ArchiveEditor`, or `WorkspaceSource` handle raises `lotm.big.BigArchiveError`; accessing a closed `ModStack` handle raises `lotm.modstack.ModStackError`.

### Exception Hierarchy
* **`lotm.EncodingError`** (`ValueError` subclass, also exported on `lotm.ini`, `lotm.strings`, and `lotm.lua`): Unknown/unsupported codec or unencodable characters raised by `to_bytes()` when `strict_encoding=True`.
* **`lotm.big.BigArchiveError`** (`RuntimeError` subclass): Base exception for archive I/O failures, missing entries, closed handles, and cooperative cancellation.
  * **`lotm.big.BigFormatError`**: Malformed BIG4 headers, truncated indices, out-of-bounds offsets, or 4 GiB (32-bit) size overflows.
  * **`lotm.big.BigSecurityError`**: Zip-Slip traversals, directory symlinks, reserved Windows DOS device names, NTFS Alternate Data Streams (`:`), extended Win32 prefixes, drive-relative paths, reserved `.lotm_stg_` prefixes, or Zip-Bomb amplification limits.
  * **`lotm.big.BigEntryNotFoundError`** (`BigArchiveError` and `KeyError` subclass): Requested virtual entry path does not exist in a `BigArchive` or `BigOverlay`.
  * **`lotm.big.BigCancelledError`** (`BigArchiveError` subclass): Cooperative cancellation triggered when `progress_callback` returns `False` during packing, extraction, comparison, or patch generation.
* **`lotm.game_ui.GameUiError`** (`RuntimeError` subclass): Base exception for `.apt`/`.const` game UI string extraction.
  * **`lotm.game_ui.GameUiIoError`**: Missing, non-regular, or unreadable `.apt`/`.const` files on disk.
  * **`lotm.game_ui.GameUiSecurityError`**: Inputs exceeding `MAX_UI_FILE_SIZE` (64 MiB), invalid `max_bytes`, or malformed pointer-aliasing amplification payloads.
* **`lotm.hash.HashCancelledError`** (`RuntimeError` subclass): Cooperative cancellation triggered when `is_cancelled()` returns truthy during `xxh3_64_file()`.
* **`lotm.ini.IniError`** (`ValueError` subclass): Base exception for `.ini`/`.inc` configuration operations.
  * **`lotm.ini.IniParseError`**: Invalid `.ini`/`.inc` extension, strict delimiter/nesting/EOF mismatches, invalid `start_level`/`active_group`, or missing `#include` targets.
  * **`lotm.ini.IniIoError`**: Missing, unreadable, or locked `.ini`/`.inc` files on disk.
  * **`lotm.ini.IniSecurityError`**: Files exceeding `MAX_INI_FILE_SIZE` (64 MiB) or caller `max_bytes`, `MAX_INI_DEPTH` (16), `#include` virtual-root escapes, or 32-bit SAGE block/identifier buffer limits.
  * **`lotm.ini.IniAmbiguousMatchError`**: Raised by `find_block()` when multiple blocks match a query.
* **`lotm.lua.LuaError`** (`ValueError` subclass): Base exception for `.lua` and embedded `BeginScript` operations.
  * **`lotm.lua.LuaParseError`**: Invalid `.lua` extension, unknown dialect version, invalid refactoring identifier, strict lexical/structural/dialect-compatibility errors, or `minify_lua()` on malformed scripts.
  * **`lotm.lua.LuaIoError`**: Missing, unreadable, or locked `.lua` files on disk.
  * **`lotm.lua.LuaSecurityError`**: Inputs exceeding `MAX_LUA_SCRIPT_SIZE` (64 MiB) or caller `max_bytes`, or `MAX_LUA_DEPTH` (32).
  * **`lotm.lua.LuaScriptWarning`** (`UserWarning` subclass, re-exported on `lotm.ini`): Emitted when formatting/minifying malformed Lua in non-strict mode falls back verbatim.
* **`lotm.map.MapError`** (`ValueError` subclass): Base exception for EA SAGE `.map` operations.
  * **`lotm.map.MapParseError`**: Malformed RefPack streams, invalid `CkMp` headers, truncated chunks, invalid UTF-8, or type/bounds mismatches.
  * **`lotm.map.MapIoError`**: Missing, unreadable, or locked `.map` files on disk.
  * **`lotm.map.MapSecurityError`**: Size, amplification, TOC count/ID, or chunk/script nesting depth limits exceeded.
  * **`lotm.map.MapValidationError`**: Semantic validation errors (for example, `MapBuilder` side/`script_lists` or side/`build_lists` count mismatches).
* **`lotm.modstack.ModStackError`** (`RuntimeError` subclass): Base exception for transactional mod deployment.
  * **`lotm.modstack.UnsupportedTemplateError`** (`ModStackError` and `ValueError` subclass): Unsupported manifest `template` version.
  * **`lotm.modstack.ManifestValidationError`** (`ModStackError` and `ValueError` subclass): Invalid manifest JSON, BOM, duplicate keys, schema, path, or operation combination.
  * **`lotm.modstack.StoreLockError`**, **`RecoveryRequiredError`**, **`DependencyLockError`**, **`DevelopmentModeError`**, **`RequirementError`**, **`DriftError`** (**`MutableDriftError`** subclass), **`TransferPolicyError`**, **`FileLockError`**, **`ModStackCancelledError`**.
* **`lotm.strings.StrError`** (`ValueError` subclass): Base exception for `.str` localisation operations.
  * **`lotm.strings.StrParseError`**: Invalid `.str` extension or strict syntax/nesting errors (unclosed entries, missing identifiers, stray `End`, orphaned statements).
  * **`lotm.strings.StrIoError`**: Missing, unreadable, or locked `.str` files on disk.
  * **`lotm.strings.StrSecurityError`**: Files exceeding `MAX_STR_FILE_SIZE` (64 MiB) or caller `max_bytes`, or 32-bit SAGE category/identifier buffer limits.
  * **`lotm.strings.StrAmbiguousMatchError`**: Raised by `StrDocument.find_entry()` when multiple entries match a query.
* **`lotm.workspace.WorkspaceCancelledError`** (`RuntimeError` subclass): Cooperative cancellation triggered when `progress_callback` returns `False` during workspace indexing or analysis.
* **`lotm.workspace.WorkspaceDocumentsReleasedError`** (`RuntimeError` subclass): Raised when an AST-dependent workspace operation (`update_entry()`, `trace_construct_usage()`, `analyze_workspace()`, etc.) is invoked after `release_documents()` or on an index built with `retain_documents=False`.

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
* [SAGE Engine Behaviour & Invariants](sage-engine.md)
* [BIG4 Archive Format Specification](big4-format.md)
* [INI Parser & AST Architecture](ini-parser.md)
* [Roadmap](ROADMAP.md)
