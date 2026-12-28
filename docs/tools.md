# Lord-of-the-Mods
# Developer Tools Guide

Standalone developer and diagnostic utilities under `tools/` for empirical SAGE `.ini`/`.inc` schema analysis, isolated candidate schema evaluation, auto-discovered C++20 OpenCppCoverage reporting, and native C++20 corpus validation and throughput benchmarking.

> **Note:** Files under `tools/` are contributor utilities excluded from published PyPI wheels and source distributions. For end-user CLI commands (`lotm big`, `lotm ini`, `lotm lua`, `lotm map`, `lotm strings`), see [`docs/cli.md`](cli.md).

---

## 1. Quick Reference

| Tool / Command | Purpose |
|---|---|
| `python tools/ini_schema_analyzer.py usage <corpus_dir> [--schema-header <path>] [-o <md>] [--no-recursive]` | Report INI/INC delimiter usage, unused schema slots, and `0`/`1`/`2`/`3+` header arity histograms |
| `python tools/ini_schema_analyzer.py export <out_py> [--schema-header <path>]` | Export `include/ini/schema.hpp` tables into an editable Python candidate schema |
| `python tools/ini_schema_analyzer.py evaluate <corpus_dir> --schema <schema_py> [flags]` | Statically diff and corpus-test a candidate schema without recompiling C++ |
| `python tools/cpp_test_coverage.py [--suite all\|<name>] [--build-dir <dir>] [--cobertura <xml>] [--keep-html <dir>] [--json] [--update-log] [flags]` | Auto-discover Catch2 suites from `tests/CMakeLists.txt`, merge OpenCppCoverage reports, and enforce `pyproject.toml` C++ coverage thresholds |
| `.\build\tools\lotm_ini_validator.exe <target> [--strict] [--check-roundtrip] [--canonical] [--format-scripts] [--skip-scripts] [--lua-version <ver>] [--iterations <N>] [-o <file>]` | Batch-validate `.ini`/`.inc` structural and embedded `BeginScript` Lua errors, roundtrip idempotence, and parse/serialize throughput |
| `.\build\tools\lotm_map_inspector.exe <target> [--tree] [--toc] [--world-info] [--objects] [--all-objects] [--hex <names\|*> ...] [--hex-limit <bytes>] [--hex-max-matches <count>] [--probe-p1] [--filter <glob>] [--dump-uncompressed <out.map>]` | Inspect EA SAGE `.map` files across loose files, directories, or `.big` archives (TOC, chunk trees, objects, hex dumps, and structural probes) |

---

## 2. Unified INI/INC Schema Analyzer (`tools/ini_schema_analyzer.py`)

`tools/ini_schema_analyzer.py` is backed by the modular `tools/schema_suite/` package:

* `tools/schema_suite/loader.py`: Consolidated `include/ini/schema.hpp` parser (`SchemaCatalog`, `build_schema_catalog()`, `is_extension_in_sync()`), Python exporter (`export_schema_python()`), and candidate schema loader (`load_candidate_schema()`).
* `tools/schema_suite/usage.py`: Corpus delimiter hit counters (`VariantStats`, `ArityBucketStats`, `DelimiterStats`), `analyze_corpus()`, and empirical arity template inference.
* `tools/schema_suite/analyzer.py`: Pre-flight static inventory diff, within-group duplicate/`=`-mismatch/shadow checks, and cross-group same-depth overlap detection.
* `tools/schema_suite/evaluator.py`: Baseline corpus caching and isolated candidate evaluation via `ConstructFile` custom `DelimiterGroup` metadata.
* `tools/schema_suite/reporter.py`: Markdown report renderers (`render_usage_report()` and `render_candidate_report()`).

All subcommands operate exclusively on `.ini` and `.inc` files and emit Markdown reports (stdout by default when `-o`/`--output` is omitted).

### 2.1 Delimiter Usage & Arity Reporting (`usage`)

Scans a corpus directory with the compiled built-in `lotm.ini` schema, maps observed block headers back to `include/ini/schema.hpp` in runtime `BUILTIN_INI_DELIMITER_GROUPS` order, lists unused schema slots, and computes `0`/`1`/`2`/`3+` header argument arity histograms with inferred template hints.

Print the Markdown report to stdout:

```powershell
python tools/ini_schema_analyzer.py usage "path\to\data\ini"
```

Write the Markdown report to a file:

```powershell
python tools/ini_schema_analyzer.py usage "path\to\data\ini" -o delimiter_usage_report.md
```

**Options:**
* `corpus_dir`: Directory containing `.ini` and `.inc` files (positional, required).
* `--schema-header <path>`: Explicit path to `include/ini/schema.hpp` (or sibling `schema_tables.hpp`). Defaults to the repository's auto-detected `include/ini/schema.hpp`; raises an error if an explicitly supplied path does not exist.
* `-o`, `--output <md>`: Optional Markdown destination path. Prints to stdout when omitted.
* `--no-recursive`: Scan only files directly inside `corpus_dir`.

If the installed editable `lotm._core` extension tables diverge from `include/ini/schema.hpp`, the report header includes a mismatch warning reminding you to rebuild (`pip install --no-build-isolation --no-deps -e .`).

### 2.2 Exporting Built-In Schemas (`export`)

Exports all built-in `G_<NAME>_L<m>` tables, inline comments, and optional wrapper levels from `include/ini/schema.hpp` into a standalone, commentable Python module.

```powershell
python tools/ini_schema_analyzer.py export candidate_schema.py
```

**Options:**
* `out_py`: Destination `.py` path (positional, required).
* `--schema-header <path>`: Optional explicit path to `include/ini/schema.hpp`.

The generated module defines `SCHEMA_GROUPS` and `OPTIONAL_LEVELS`:

```python
SCHEMA_GROUPS: dict[str, list[list[str]]] = {
    "G_OBJECT": [
        ["Object", "ChildObject", "ObjectReskin"],           # L0
        ["AddModule", "ReplaceModule", "InheritableModule"], # L1 (optional)
        ["Draw =", "Body =", "Behavior ="],                  # L2
        ["= OVERRIDE", "= FCurve"],                          # L3
        ["Animation =", "UnitSpecificSounds"],               # L4
    ],
}

OPTIONAL_LEVELS: dict[str, list[int]] = {
    "G_OBJECT": [1],
}
```

You can rename, fuse, or split groups, move delimiters across levels, toggle `=`, comment out entries with `#`, or adjust interior optional wrapper levels (level `0` and the final level of any group cannot be optional).

### 2.3 Evaluating Candidate Schemas (`evaluate`)

Loads a candidate Python schema, runs static conflict/overlap analysis against the built-in baseline, and evaluates every `.ini` and `.inc` file in the corpus without modifying or recompiling C++ `schema.hpp`.

```powershell
python tools/ini_schema_analyzer.py evaluate "path\to\data\ini" --schema candidate_schema.py --check-roundtrip -o schema_report.md
```

**Options:**
* `corpus_dir`: Directory containing `.ini` and `.inc` files to test against (positional, required).
* `--schema <schema_py>`: Path to the Python candidate schema module (required).
* `--check-roundtrip`: Re-parse `candidate.print()` under the candidate schema to verify serialization idempotence.
* `--strict-warnings`: Return exit code `1` if style warnings differ from the built-in baseline.
* `--no-recursive`: Scan only files directly inside `corpus_dir`.
* `--max-diffs <N>`: Cap the number of per-file diff sections rendered in the Markdown report (default: `30`).
* `-o`, `--output <md>`: Optional Markdown destination path. Prints to stdout when omitted.

**Exit Codes:**
* `0`: Candidate schema is **SAFE** (zero fatal parse errors, new structural errors, AST diffs, `start_level` shifts, or roundtrip faults — and zero warning diffs when `--strict-warnings` is active).
* `1`: Schema load/validation error, hard corpus regression, or warning drift under `--strict-warnings`.

### 2.4 Recommended Schema Iteration Workflow

1. Run `usage` on a retail/mod corpus to inspect unused delimiters, `=` variants, and arity histograms.
2. Run `export candidate_schema.py` and edit `SCHEMA_GROUPS` / `OPTIONAL_LEVELS`.
3. Run `evaluate <corpus_dir> --schema candidate_schema.py --check-roundtrip` until the report verdict is `SAFE` and static conflicts are clean.
4. Port the verified changes into `include/ini/schema.hpp`, rebuild the C++ targets and editable extension, and re-run `usage` to confirm extension sync.

---

## 3. Standalone C++ INI Validator & Benchmark (`tools/ini_validator.cpp`)

`lotm_ini_validator` links directly against the C++20 `lotm_ini` static library (bypassing Python) to batch-validate structural parsing, test lossless or canonical roundtrip idempotence, and measure raw native parse and serialization throughput.

### 3.1 Building `lotm_ini_validator`

Developer C++ tools are gated behind `-DLOTM_BUILD_TOOLS=ON` and are not built by default. From an **x64 Native Tools Command Prompt**, configure with Ninja:

Debug build (for development and debugging):

```powershell
cmake -B build -S . -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON -DLOTM_BUILD_TOOLS=ON
```

Release build (recommended for accurate throughput benchmarking):

```powershell
cmake -B build -S . -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DLOTM_BUILD_TOOLS=ON
```

Build the validator executable:

```powershell
cmake --build build --target lotm_ini_validator
```

### 3.2 Usage & Options

Validate a corpus with roundtrip and canonical formatting checks across multiple benchmark iterations:

```powershell
.\build\tools\lotm_ini_validator.exe "path\to\data\ini" --strict --check-roundtrip --canonical --iterations 5
```

Validate and emit formatted output for a single file:

```powershell
.\build\tools\lotm_ini_validator.exe "path\to\weapon.ini" --canonical -o weapon_canonical.ini
```

**Options:**
* `<path-to-ini-folder-or-file>`: Single `.ini`/`.inc` file or directory to scan recursively (positional, required).
* `--strict`: Abort parsing each file on structural errors (`IniParseError`) and mark it failed.
* `--check-roundtrip`: Re-parse serialized output (`parsed.print(format_opts)`) on pass 1 and assert that a second `print(format_opts)` produces byte-identical text.
* `--canonical`: Serialize and roundtrip-check using `lotm::ini::IniFormatOptions::canonical()` (which enables embedded Lua script formatting) instead of default lossless options.
* `--format-scripts`: Enable formatting of embedded `BeginScript`/`EndScript` Lua bodies via `lotm_lua` during serialization and roundtrip checks.
* `--skip-scripts`: Skip validating embedded `BeginScript`/`EndScript` Lua bodies during validation (by default, embedded scripts are validated for lexical, structural, and dialect-compatibility errors).
* `--lua-version <ver>`: Select the target Lua dialect version for embedded script validation and formatting (default: `4.0`).
* `--iterations <N>`: Repeat parse + serialize `N` times (`N >= 1`, default `1`) to collect steady-state throughput timings. Invalid values exit with code `1`.
* `-o`, `--output <file>`: Write serialized output to `<file>` (applies to single-file targets only; emits a warning to `stderr` if used with a directory).

### 3.3 Errors-Only Scope & Throughput Metrics

* **Structural & Embedded Script Errors Scope:** `lotm_ini_validator` reports `parsed.errors` (strict parse errors and non-strict structural errors skipped by SAGE) alongside embedded `BeginScript` Lua syntax/compatibility errors (`[LUA SCRIPT ERROR]`, unless `--skip-scripts`) and non-destructive Lua formatting fallback warnings (`[LUA FORMAT WARNING]`, when `--format-scripts` or `--canonical` is active). Visual INI style warnings (`parsed.warnings`) are intentionally excluded — use `lotm ini check --warnings` for style diagnostics.
* **Benchmark Isolation:** `Parse Time (ms)` measures `ConstructFile` construction across all iterations (`MiB/s` computed from successfully parsed input bytes, plus `files/s`). `Serialize Time (ms)` measures `parsed.print(format_opts)` across all iterations (`MiB/s` computed from actual serialized output bytes). Disk output (`-o`) and `--check-roundtrip` verification run on iteration 1 only and are excluded from core parse and serialize timings.
* **Exit Codes:** Returns `0` when `Failed == 0` (including zero roundtrip mismatches), or `1` on argument errors, I/O errors, strict parse errors, exceptions, or roundtrip mismatches.

---

## 4. C++ Catch2 Coverage Runner (`tools/cpp_test_coverage.py`)

`tools/cpp_test_coverage.py` is a stdlib-only Python 3.12+ runner used by CI and contributors to run `OpenCppCoverage.exe` across compiled Debug Catch2 suites without maintaining a hardcoded executable list. It is excluded from published wheels, source distributions (`sdist.exclude` in `pyproject.toml`), `pytest` collection (`testpaths = ["tests/python"]`), and Python coverage (`[tool.coverage.run].source = ["lotm"]`).

### 4.1 Auto-Discovery & `pyproject.toml` Defaults

* Parses `catch_discover_tests(<target>)` declarations from `[tool.lotm.coverage].cmake_tests` (default: `tests/CMakeLists.txt`), stripping `#` comments. Targets matching `^lotm_(.+)_tests$` map to short suite names (for example, `lotm_map_tests` → `map`); other targets keep their full name.
* Loads defaults directly from `pyproject.toml`:
  * `--version` ← `[project].version`
  * `--min-coverage` ← `[tool.lotm.coverage].cpp_fail_under` (`95`)
  * `--cmake-tests` ← `[tool.lotm.coverage].cmake_tests` (`tests/CMakeLists.txt`)
  * `--log` ← `[tool.lotm.coverage].coverage_log` (`docs/coverage-log.md`)

### 4.2 Usage & Options

```powershell
python tools/cpp_test_coverage.py --suite all
python tools/cpp_test_coverage.py --suite map --json
python tools/cpp_test_coverage.py --suite all --cobertura cpp-coverage.xml --keep-html coverage_cpp
python tools/cpp_test_coverage.py --suite all --update-log
```

**Options:**
* `--suite <name>`: Discovered suite name or `all` (default: `all`).
* `--build-dir <dir>`: CMake build directory relative to repository root (default: `build`).
* `--temp-dir <dir>`: Directory for intermediate `.cov` files and temporary HTML output (default: system temp directory).
* `--cmake-tests <path>`: Override path to the CMake Catch2 manifest.
* `--html <index.html>`: Parse an existing OpenCppCoverage HTML report without re-running tests.
* `--cobertura <path>`: Export merged Cobertura XML on the final OpenCppCoverage pass.
* `--keep-html <dir>`: Retain the generated HTML coverage report directory (otherwise removed on exit).
* `--json`: Emit a machine-readable summary (`{version, cpp_pct, threshold, suites, passed}`) instead of the Markdown table.
* `--update-log`: Update only the target `--version` section in the configured coverage log (never used in CI).
* `--version <ver>`: Override the target version heading for `--update-log` / `--json`.
* `--log <path>`: Override the coverage log path.
* `--min-coverage <pct>`: Override the minimum overall C++ line coverage threshold.
* `--quiet` / `--no-quiet`: Suppress verbose OpenCppCoverage module output (default: `--quiet`).

**Exit Codes:**
* `0`: Coverage completed and met or exceeded `--min-coverage`.
* `1`: Missing manifest/executable, zero discovered suites, OpenCppCoverage error/timeout, or overall coverage below `--min-coverage`.

---

## 5. Standalone C++ MAP Corpus Inspector (`tools/map_inspector.cpp`)

`lotm_map_inspector` links directly against `lotm_map` and `lotm_big` to inspect EA SAGE `.map` files from loose paths, directories, or `.big` archives without requiring Python.

### 5.1 Building `lotm_map_inspector`

Built alongside other developer tools when `-DLOTM_BUILD_TOOLS=ON` is configured:

```powershell
cmake --build build --target lotm_map_inspector
```

### 5.2 Usage & Options

```powershell
.\build\tools\lotm_map_inspector.exe "path\to\maps.big" --tree --toc --world-info --filter "*.map"
.\build\tools\lotm_map_inspector.exe "path\to\map.map" --hex BlendTileData --hex-limit 128
```

**Options:**
* `<map-file|directory|big-archive>`: Loose `.map` file, directory, or `.big` archive to scan (positional, required).
* `--tree`: Print the chunk hierarchy summary.
* `--toc`: Print the `CkMp` Table of Contents entries.
* `--world-info`: Print decoded `WorldInfo` dictionary properties.
* `--objects`: Print summary object information (use `--all-objects` for full listing).
* `--hex <name1,name2|*>`: Dump raw bytes of matching chunks (accepts one or more comma-separated chunk names or `*`).
* `--hex-limit <bytes>`: Cap the number of bytes printed per hex dump.
* `--hex-max-matches <count>`: Cap the number of matching chunks dumped per invocation.
* `--probe-p1`: Run structural probes across `BlendTileData`, `PolygonTriggers`/`TriggerAreas`, and `PlayerScriptsList`.
* `--filter <glob>`: Restrict scanned entries inside a directory or `.big` archive by glob pattern.
* `--dump-uncompressed <out.map>`: Write decompressed `CkMp` bytes to `<out.map>` (single-file target).
