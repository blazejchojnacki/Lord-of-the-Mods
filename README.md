# Lord-of-the-Mods (lotm)

[![PyPI version](https://img.shields.io/pypi/v/lord-of-the-mods.svg?color=blue)]([https://pypi.org/project/lord-of-the-mods/](https://pypi.org/project/lord-of-the-mods/))
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows_x64-0078D6.svg?logo=windows&logoColor=white)](https://www.microsoft.com/windows/)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](https://www.gnu.org/licenses/gpl-3.0)
[![Code Style](https://img.shields.io/badge/C%2B%2B-20-00599C.svg?logo=cplusplus&logoColor=white)](https://en.cppreference.com/w/cpp/20)
[![Python Coverage](https://img.shields.io/badge/coverage--python-100%25-brightgreen)](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/coverage-log.md)
[![C++ Coverage](https://img.shields.io/badge/coverage--c%2B%2B-95%25-brightgreen)](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/coverage-log.md)

A high-performance C++20 and Python toolkit designed for modding EA *The Battle for Middle-earth* games.

## Features
- **Fast BIG4 Unpacking:** Extract `.big` archives to disk or directly to memory buffers with strict security validation, overwrite scanning, and transactional `safe_mode` rollback.
- **Byte-Fidelity Repacking:** Creates SAGE-compliant `.big` archives on disk or directly to in-memory buffers with alphabetical binary-search index ordering and EA build tag alignment.
- **Archive Diffing & Delta Patching:** Compare two archives byte-for-byte and automatically generate minimal, standalone patch archives containing only additions and modifications.
- **Load-Order Emulation:** Emulate SAGE engine virtual file trees to resolve the effective "last-wins" entries across an entire load-order sequence of multiple archives.
- **Lossless INI/INC Parsing, Validation & Repair (`lotm.ini`):** Parse, validate, non-destructively repair, inspect, and format SAGE `.ini` and `.inc` configuration files with 100% roundtrip fidelity, compile-time arity templates, unordered glob AST queries and zero-copy cross-parent moves, zero-copy memory-mapped ingestion, automatic UTF-8 BOM/UTF-16/Windows-1252 encoding detection, virtual chroot `#include` security, and action-first `lotm ini check/fix/inspect` CLI subcommands.
- **Dedicated STR Localization Handling (`lotm.strings`):** Parse, query (with `*`/`?` wildcards and pointer-identity removal), format, diff-check, and validate `.str` localization dictionaries with flexible `<Category>:<Identifier>` support, `StrFormatOptions`, and action-first `lotm strings check/fix/inspect` CLI subcommands.
- **Zero-Copy Archive-to-AST Pipeline (`lotm.pipeline`):** Edit `.ini`, `.inc`, and `.str` ASTs or run pluggable `EntryStage` transformations directly over `BigArchive` or `BigOverlay` payloads and pack to memory, disk, or standalone delta patches.
- **Cross-File Workspace Indexing & Diagnostics (`lotm.workspace`):** Index disk workspaces, `.big` archives, and `BigOverlay` stacks to resolve `#include`/`#define` graphs, trace construct and `.str` localization usage, detect orphans and missing references, and analyze SAGE incremental-patching duplicates and overlay shadowing.
- **Python 3.12+ Bindings:** C++ performance accessible directly in Python via `nanobind` with Python `3.13`/`3.14` `abi3` forward-compatibility support.

## Requirements
- Windows 11 (x64)
- Python 3.12+

## Documentation
The `lotm` project provides comprehensive documentation for contributors and users:
* **[Python API Reference](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/python-api.md)**: Programmatic archive extraction, packing, diffing, overlay emulation, INI/INC configuration ASTs, STR localization dictionaries, pipeline, and workspace indexing/diagnostics APIs.
* **[Command-Line Tools](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/cli.md)**: Standalone terminal instructions for BIG archive operations and action-first INI/INC and STR checking, fixing, and inspection.
* **[Developer Tools Guide](https://github.com/blazejchojnacki/Lord-of-the-Mods/blob/main/docs/tools.md)**: Contributor guide for `tools/ini_schema_analyzer.py`, `tools/schema_suite/`, and the standalone C++ `lotm_ini_validator` validator and throughput benchmark.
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
