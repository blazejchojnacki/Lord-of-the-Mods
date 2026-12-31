# Lord-of-the-Mods (lotm)

[![PyPI version](https://img.shields.io/pypi/v/lord-of-the-mods.svg?color=blue)](https://pypi.org/project/lord-of-the-mods/)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows_x64-0078D6.svg?logo=windows&logoColor=white)](https://www.microsoft.com/windows/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![Code Style](https://img.shields.io/badge/C%2B%2B-20-00599C.svg?logo=cplusplus&logoColor=white)](https://en.cppreference.com/w/cpp/20)
[![Python Coverage](https://img.shields.io/badge/coverage--python-100%25-brightgreen)](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/coverage-log.md)
[![C++ Coverage](https://img.shields.io/badge/coverage--c%2B%2B-96%25-brightgreen)](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/coverage-log.md)

A high-performance C++20 and Python toolkit designed for modding EA *The Battle for Middle-earth* games.

## Features
- **Fast BIG4 Unpacking:** Extract `.big` archives or `BigOverlay` stacks to disk or memory (including offset-based bounded reads via `offset`/`max_bytes`, native atomic single-entry `extract_entry_to_file`, glob or exact-list filtering, overwrite scanning, and transactional `safe_mode` rollback) with strict security validation.
- **Byte-Fidelity & Streaming Repacking:** Create SAGE-compliant `.big` archives on disk, in memory, or via constant-memory multi-source range streaming (`BigPacker.pack_from_sources`) with ASCII binary-search index ordering and EA `L219` build tag alignment.
- **Archive Diffing & Delta Patching:** Compare archives or `BigOverlay` stacks byte-for-byte with progress telemetry, paired `BigDiffModifiedEntry` size deltas, and minimal standalone delta patch generation.
- **Load-Order Emulation:** Emulate SAGE engine virtual file trees with `BigOverlay` to inspect full load-order override history (`resolve_all`), scan overwrites, and extract effective entries across multiple archives.
- **Native `XXH3-64` Hashing (`lotm.hash`):** High-throughput C++20 `XXH3-64` buffer hashing (`xxh3_64_bytes`), sequential Win32 streaming file hashing (`xxh3_64_file` with cooperative progress/cancellation, extended-length `\\?\` paths, and `.winerror` sharing/lock preservation), and incremental streaming (`Xxh3_64Hasher`) backed by vendored `xxHash` v0.8.3.
- **Transactional Mod Deployment (`lotm.modstack`):** SQLite WAL-backed, lock-free transactional deployment engine for Windows NTFS (`enable`, `disable`, `reload`, `sync`, `verify`, `recover`, `projected_files`), supporting `hardlink`/`copy`/`move` transfer modes, Template-1 JSON manifests (`DEPLOY`, `REMOVE`, `REQUIRE`), DAG dependency locks, two-stage crash recovery, snapshot-only vanilla baselines (`initiate_game`/`materialize_payloads`), library discovery (`scan_library`), single global developer mode (`set_development_mode`), revision history (`restore_library_revision`, `delete_revision`, `prune_revisions`), manifest authoring/diffing (`register_mod_from_directory`, `capture_installed_mod`, `diff_snapshots`, `diff_mod_manifests`), and the 19-subcommand `lotm modstack` CLI with `--json` output.
- **Lossless INI/INC Parsing, Validation & Repair (`lotm.ini`):** Parse (with configurable `max_bytes`), validate (including embedded `BeginScript` Lua bodies by default, with `--skip-scripts` opt-out), non-destructively repair, inspect, and format (with opt-in `--format-scripts` and `preserve_trailing_newline`) SAGE `.ini` and `.inc` configuration files with 100% roundtrip fidelity, structured `allowed_child_specs()` arity templates, `validate_move()`, leaf `.clone()`, atomic `.update()`, unordered glob AST queries and zero-copy cross-parent moves, zero-copy memory-mapped ingestion, automatic UTF-8 BOM/UTF-16/Windows-1252 encoding and line-ending fidelity (`to_bytes()` -> `EncodeResult`), virtual chroot `#include` security, and action-first `lotm ini check/fix/inspect` CLI subcommands.
- **First-Class SAGE Lua 4.0 & Extensible Dialect Support (`lotm.lua`):** Parse (with configurable `max_bytes`), validate with strict Lua 4.0 dialect-compatibility checks (extensible via `--lua-version`), lint against the built-in SAGE engine API registry, format deterministically, minify, serialize with encoding/line-ending preservation (`to_bytes()` -> `EncodeResult`), and refactor (exact byte-offset `rename_string_argument` and `rename_symbol`) standalone `.lua` scripts and embedded INI `BeginScript` blocks via native C++20 `lotm_lua` and `lotm lua check/fix/inspect` CLI subcommands.
- **Dedicated STR Localization Handling (`lotm.strings`):** Parse (with configurable `max_bytes`), query (with `*`/`?` wildcards, source-line tracking, and pointer-identity removal), format (`StrFormatOptions`, `preserve_trailing_newline`), serialize with encoding/line-ending fidelity (`to_bytes()` -> `EncodeResult`), diff-check, detect duplicates (`find_duplicates()`), validate (`validate()` -> `StrDiagnostic`), clone/update entries atomically, and run action-first `lotm strings check/fix/inspect` CLI subcommands.
- **SAGE Map & World Data (`lotm.map`):** Read/write EA `CkMp` and `EAR\0` RefPack `.map` files handle-free with lossless chunk retention, binary `Dict` decoding/encoding (BOM-less UTF-16LE), zero-copy fast-path reference extraction (`extract_map_references`), world/script ASTs and disassembler, BFME2/BFME1 programmatic `MapBuilder`, `HeightMapData`/`BlendTileData` terrain & minimap rendering, zero-dependency PNG/TGA exporters, batch diagnostics, and `lotm map check/fix/inspect` CLI subcommands.
- **Game UI String Extraction (`lotm.game_ui`):** Scan EA SAGE `.apt` and `.const` UI files safely with bounded memory budgets to extract constant-pool strings, ActionScript string literals, and `CATEGORY:Identifier` `.str` localization keys.
- **Zero-Copy Archive-to-AST Pipeline (`lotm.pipeline`):** Edit `.ini`, `.inc`, `.str`, `.lua`, and `.map` documents via `ArchiveEditor`, open one-shot ASTs directly from archives or overlays (`open_ini_from_big`, `open_str_from_big`, `open_lua_from_big`, `open_map_from_big`), or run pluggable `EntryStage` transformations (`IniAstStage`, `StrAstStage`, `FormatConfigStage`, `LuaAstStage`, `LuaFormatStage`, `LuaValidateStage`, `MapStage`) with encoding/compression preservation and constant-memory streaming repacking (`ArchiveEditor.save()`), in-memory serialization, or standalone delta patches.
- **Cross-File Workspace Indexing & Diagnostics (`lotm.workspace`):** Index composite mod/game directories (`*.big` + `lang/*.big` layered beneath loose files), `.big` archives, and `BigOverlay` stacks (`.ini`, `.inc`, `.str`, `.lua`, `.apt`, `.const`, `.map`), resolve `.exe` + `-mod` launch load orders (`resolve_game_load_order()`), apply live in-memory `overrides` and incremental `update_entry()` updates with cooperative `progress_callback` cancellation, trace exact-coordinate construct and `.str` usage (including UI, `.map`, and opt-in binary scanning), extract Lua call sites and W3D sub-object targets, and run scoped patch-aware and script cross-reference diagnostics (`report_filter`, `report_orphans`, engine-reserved `.str` allowlists).
- **Python 3.12+ Bindings:** C++ performance accessible directly in Python via `nanobind` with Python `3.13`/`3.14` `abi3` forward-compatibility support.

## Requirements
- Windows 11 (x64)
- Python 3.12+

## Documentation
The `lotm` project provides comprehensive documentation for contributors and users:
* **[Python API Reference](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/python-api.md)**: Programmatic archive extraction, packing, diffing, overlay emulation, native `XXH3-64` hashing, transactional mod deployment (`lotm.modstack`), INI/INC configuration ASTs, SAGE Lua 4.0 parsing/linting/formatting/refactoring, `.map` world data, STR localization dictionaries, pipeline, and workspace indexing/diagnostics APIs.
* **[Command-Line Tools](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/cli.md)**: Standalone terminal instructions for BIG archive operations, action-first INI/INC, Lua, MAP, and STR checking, fixing, and inspection, and `lotm modstack` deployment management.
* **[SAGE Lua Support Guide](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/lua-support.md)**: User guide for Lua 4.0 dialect compatibility, CLI workflows, `BeginScript` integration, SAGE API linting, and cross-file workspace checks.
* **[Developer Tools Guide](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/tools.md)**: Contributor guide for `tools/ini_schema_analyzer.py`, `tools/schema_suite/`, `tools/cpp_test_coverage.py`, and the standalone C++ `lotm_ini_validator` validator and throughput benchmark.
* **[SAGE Engine Behavior & Invariants](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/sage-engine.md)**: Runtime load-order rules, incremental INI object patching semantics, construct namespaces, preprocessor behavior, and legacy 32-bit engine limits.
* **[BIG4 Format Specs](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/big4-format.md)**: Deep technical details regarding the BIG4 binary layout and SAGE engine alignment quirks.
* **[INI Parser & AST Specs](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/ini-parser.md)**: Architectural overview of the zero-copy SAGE `.ini` and `.inc` lexer, compile-time schema tables, `StableVector` AST, and iterative serializer.
* **[Contributing Guide](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/CONTRIBUTING.md)**: Development, compilation, and testing workflows for C++ and Python.
* **[Roadmap](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/ROADMAP.md)**: Architectural principles and planned feature tracks.
* **[Coverage Log](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/coverage-log.md)**: Current C++ Catch2 and Pytest coverage benchmarks.
* **[Changelog](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/CHANGELOG.md)**: Release history and feature notes.

## Installation and use

Install the pre-compiled library via pip:
```cmd
pip install lord-of-the-mods
```

## Testing

Install the test dependencies and run the pytest suite against the editable C++ extension:

```cmd
pip install -e ".[test]"
```
```cmd
pytest tests/python -v
```

## License

This project is licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later). See the `LICENSE.md` file for the full license text.

## Acknowledgments

Developed with architectural and implementation assistance from Google Gemini.
