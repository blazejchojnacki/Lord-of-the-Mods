# Lord-of-the-Mods
# Command-Line Interface (CLI)

`lotm` provides terminal commands to inspect, pack, extract, and compare EA BIG4 archives, scan, format, and inspect SAGE `.ini` and `.inc` configuration files, and check, fix, and inspect SAGE `.str` localization files.

## 1. Quick Reference

| Command | Action |
|---|---|
| `lotm big pack <source_dir> [-o <out.big>]` | Pack a directory into a BIG4 archive |
| `lotm big unpack <archive> [-o <out_dir>] [-f <pattern>] [--safe]` | Extract an archive into a target directory |
| `lotm big diff <base.big> <target.big> [-o <patch.big>]` | Compare two archives and generate a delta patch |
| `lotm big overlay <archive1> <archive2> ...` | Emulate SAGE load-order and preview virtual file tree |
| `lotm ini scan <target> [-o <report>] [--strict] [--show-warnings] [--warn-as-error]` | Scan `.ini` and `.inc` files for structural errors and style warnings |
| `lotm ini format <file> [-o <out>] [--strict] [flags]` | Format a `.ini` or `.inc` file with normalized indentation and optional style rules |
| `lotm ini inspect <file> [--strict] [--show-warnings] [--warn-as-error]` | Display detected schemas, AST block breakdown, macro counts, and diagnostics |
| `lotm strings check <target> [--syntax] [--format] [--diff] [-o <report>] [flags]` | Read-only syntax and formatting check for `.str` files or directories |
| `lotm strings fix <target> [-o <out>] [--strict] [--dry-run] [--diff] [flags]` | Format one or more `.str` files in-place or to a destination path |
| `lotm strings inspect <file> [--strict]` | Display `.str` entry counts, category breakdown, and structural errors |
| `python -m lotm ...` | Fallback umbrella module execution |
| `lotm-big ...` | Domain alias shortcut for BIG operations |

---

## 2. Packing Archives (`lotm big pack`)

Compresses a folder structure into a `.big` archive, automatically normalizing path separators, sorting the index table alphabetically for SAGE binary search compatibility, and applying EA `L219` header padding.

```cmd
lotm big pack "mod_workspace/data" -o "my_mod.big"
```

**Options:**
* `source_dir`: Directory containing source files (Positional, Required).
* `-o`, `--output`: Destination archive path (Default: `./packed_archive.big`).
* `-v`, `--verbose`: Enable detailed file-by-file packing telemetry on stdout.

---

## 3. Unpacking Archives (`lotm big unpack`)

Extracts entries from a BIG4 container while enforcing path sanitization, amplification ratio quotas, and Win32 device checks.

```cmd
lotm big unpack "my_mod.big" -o "workspace_dump" -f "data/ini/*.ini"
```

**Options:**
* `archive`: Path to the source `.big` file (Positional, Required).
* `-o`, `--output`: Target extraction directory (Default: `./extracted_files`).
* `-f`, `--filter`: Optional glob pattern (`*`, `?`) to selectively extract matching files.
* `--safe`: Stage extracted files into a hidden same-volume directory and commit transactionally with rollback on cancellation or I/O error.
* `-v`, `--verbose`: Enable detailed extraction telemetry and list existing overwrite collisions before extracting.

---

## 4. Archive Comparison & Delta Patching (`lotm big diff`)

Compares a base archive against a modified archive and prints a primary summary to stdout detailing added, removed, and modified files. Can automatically pack these differences into a minimal delta patch archive.

```cmd
lotm big diff "vanilla.big" "modded.big" -o "release_patch.big"
```

**Options:**
* `base_archive`: Path to the baseline `.big` file (Positional, Required).
* `target_archive`: Path to the modified `.big` file (Positional, Required).
* `-o`, `--output`: Optional destination path to generate a delta patch `.big` containing only modified and added files.
* `-f`, `--filter`: Optional glob pattern to restrict the scope of the comparison.
* `-v`, `--verbose`: Output the exact names and sizes of individual changed files directly to stdout.

---

## 5. Load-Order Emulation (`lotm big overlay`)

Simulates the SAGE engine's alphabetical or explicit archive load-order priority, resolving the "last-wins" effective virtual file tree, and printing the results to stdout.

```cmd
lotm big overlay "03_mod.big" "01_patch.big" -f "*.dds"
```

**Options:**
* `sources`: A directory path (to mount all `.big` files alphabetically) or a sequence of explicit `.big` file paths evaluated in the given order.
* `-f`, `--filter`: Optional glob pattern to inspect specific resolved files.
* `-v`, `--verbose`: Output the override history and winning source archive for each resolved file directly to stdout.

---

## 6. Scanning Configuration Files (`lotm ini scan`)

Scans a single `.ini` or `.inc` file—or recursively scans an entire directory tree—for delimiter mismatches, negative nesting levels, and unclosed blocks at EOF.

```cmd
lotm ini scan "mod_workspace/data/ini" -o "scan_report.txt" --strict
```

**Options:**
* `target`: Path to a `.ini` or `.inc` file, or a directory to scan recursively (Positional, Required).
* `-o`, `--output`: Optional destination file path to save the diagnostic scan report.
* `--strict`: Exit with a non-zero error code (`1`) if any structural or delimiter errors are detected.
* `--show-warnings`: Include style warnings (such as missing `=` delimiters) in the scan report.
* `--warn-as-error`: Display style warnings and exit with a non-zero error code (`1`) if any are found.

---

## 7. Formatting Configuration Files (`lotm ini format`)

Parses a SAGE `.ini` or `.inc` file into its AST representation and serializes it back with normalized 4-space block indentation while preserving all inline comments, standalone comments, `#define` macros, and `#include` directives. Optional style flags allow normalizing delimiters, closing tokens, headers, statement spacing, comments, and blank lines.

```cmd
lotm ini format "mod_workspace/data/ini/weapon.ini" -o "weapon_formatted.ini" --strict --canonical
```

**Options:**
* `file`: Path to the source `.ini` or `.inc` file (Positional, Required).
* `-o`, `--output`: Destination file path (Default: overwrites `file` in-place).
* `--strict`: Abort formatting and exit with a non-zero status code if any structural errors exist in the input file.
* `--enforce-equals`: Emit canonical `=` for delimiters that canonically expect `=`.
* `--normalize-ends`: Normalize closing keywords (`END`, `end`) to `"End"` and script closures to `"EndScript"`.
* `--normalize-headers`: Collapse extra whitespace in block and script headers.
* `--normalize-equals`: Normalize spacing around `=` in key-value statements to `Key = Value`.
* `--normalize-comments`: Normalize comment prefixes (`//` or `;`) to canonical `; `.
* `--coalesce-blank-lines`: Collapse runs of multiple consecutive blank lines into a single blank line.
* `--canonical`: Enable all style normalization rules at once.

---

## 8. Inspecting Configuration Files (`lotm ini inspect`)

Parses a `.ini` or `.inc` configuration file and prints a structural summary report detailing the recognized starting nesting level, detected PascalCase schemas, `#define` count, `#include` count, top-level block frequency breakdown, and any non-strict errors or style warnings.

```cmd
lotm ini inspect "mod_workspace/data/ini/object/gondor/aragorn.ini" --show-warnings
```

**Options:**
* `file`: Path to the `.ini` or `.inc` file to inspect (Positional, Required).
* `--strict`: Fail with a non-zero status code if the file contains structural errors.
* `--show-warnings`: Display style warnings detected while parsing the file.
* `--warn-as-error`: Display style warnings and fail with a non-zero status code if any are present.

---

## 9. Checking Localization Files (`lotm strings check`)

Runs a strictly read-only syntax and/or formatting check on a single `.str` file or directory tree. Exits with code `0` when all checked files are clean and code `1` when syntax errors or formatting changes are detected.

```cmd
lotm strings check "mod_workspace/lang" --syntax --format --canonical --diff
```

**Options:**
* `target`: Path to a `.str` file or directory to check (Positional, Required).
* `--no-recursive`: Only check `.str` files directly inside `target` when `target` is a directory.
* `--syntax`: Check for structural and `<Category>:<Identifier>` header errors (enabled by default unless only format flags are passed).
* `--format`: Check whether files match formatted output.
* `--diff`: Print unified diffs for files that would be reformatted (implies `--format`).
* `-o`, `--output`: Optional destination file path to write the check report atomically.
* `--normalize-ends`: Normalize closing keywords (`END`, `end`) to `"End"`.
* `--normalize-headers`: Collapse redundant whitespace in entry category and identifier headers.
* `--normalize-comments`: Normalize comment prefixes (`//` or `;`) to canonical `; `.
* `--coalesce-blank-lines`: Collapse runs of multiple consecutive blank lines into a single blank line.
* `--canonical`: Enable all `.str` style normalization rules at once.

---

## 10. Formatting Localization Files (`lotm strings fix`)

Formats a single `.str` file or directory tree atomically in-place (or to an explicit `-o` path for a single file).

```cmd
lotm strings fix "mod_workspace/lang" --canonical --dry-run --diff
```

**Options:**
* `target`: Path to a `.str` file or directory to format (Positional, Required).
* `--no-recursive`: Only fix `.str` files directly inside `target` when `target` is a directory.
* `-o`, `--output`: Destination file path (only valid when fixing a single `.str` file).
* `--strict`: Abort if any structural parse errors exist in an input file.
* `--dry-run`: Preview how many files would change without modifying disk.
* `--diff`: Print unified diffs for files that change.
* `--normalize-ends`, `--normalize-headers`, `--normalize-comments`, `--coalesce-blank-lines`, `--canonical`: Style normalization toggles matching `lotm strings check`.

---

## 11. Inspecting Localization Files (`lotm strings inspect`)

Parses a `.str` localization file and prints entry counts, a sorted category frequency breakdown, and any non-strict structural errors.

```cmd
lotm strings inspect "mod_workspace/lang/lotr.str" --strict
```

**Options:**
* `file`: Path to the `.str` file to inspect (Positional, Required).
* `--strict`: Fail with a non-zero status code if the file contains structural errors.
