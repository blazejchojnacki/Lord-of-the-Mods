# Lord-of-the-Mods
# Command-Line Interface (CLI)

`lotm` provides terminal commands to inspect, pack, extract, and compare EA BIG4 archives, and check, fix, and inspect SAGE `.ini`/`.inc` configuration files and `.str` localization files.

## 1. Quick Reference

| Command | Action |
|---|---|
| `lotm big pack <source_dir> [-o <out.big>]` | Pack a directory into a BIG4 archive |
| `lotm big unpack <archive> [-o <out_dir>] [-f <pattern>] [--safe]` | Extract an archive into a target directory |
| `lotm big diff <base.big> <target.big> [-o <patch.big>]` | Compare two archives and generate a delta patch |
| `lotm big overlay <archive1> <archive2> ...` | Emulate SAGE load-order and preview virtual file tree |
| `lotm ini check <target> [--syntax] [--format] [--arity] [--warnings] [--diff] [-o <report>] [flags]` | Read-only syntax, arity, warning, and formatting check for `.ini`/`.inc` files or directories |
| `lotm ini fix [target] [--format] [--repair] [--unsafe-fixes] [--tidy] [--to-utf8] [flags]` | Format, repair, or re-encode `.ini`/`.inc` files (prints help when invoked without action flags) |
| `lotm ini inspect <file> [--strict] [--show-warnings] [--warn-as-error]` | Display detected schemas, AST block breakdown, macro counts, and diagnostics |
| `lotm strings check <target> [--syntax] [--format] [--diff] [-o <report>] [flags]` | Read-only syntax and formatting check for `.str` files or directories |
| `lotm strings fix [target] [--format] [--to-utf8] [-o <out>] [--strict] [--dry-run] [--diff] [flags]` | Format or re-encode `.str` files (prints help when invoked without action flags) |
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

## 6. Checking Configuration Files (`lotm ini check`)

Runs a strictly read-only syntax, arity, warning, and/or formatting check on a single `.ini`/`.inc` file or directory tree. Exits with code `0` when all checked files are clean and code `1` when any enabled check reports findings. Clean reports print to stdout; reports with findings print to stderr (unless `-o` is specified).

```cmd
lotm ini check "mod_workspace/data/ini" --syntax --warnings --format --canonical --diff
```

**Options:**
* `target`: Path to a `.ini`/`.inc` file or directory to check (Positional, Required).
* `--no-recursive`: Only check `.ini`/`.inc` files directly inside `target` when `target` is a directory.
* `--syntax`: Check for structural parse and AST validation errors (enabled by default when none of `--syntax`, `--format`, `--arity`, `--warnings`, `--diff`, or style flags are passed).
* `--format`: Check whether files match formatted output via `check_ini_format()`.
* `--arity`: Check for block header argument arity mismatches (`arity-mismatch`).
* `--warnings`: Check all style warnings (`arity-mismatch`, `missing-equals`, `unexpected-equals`).
* `--diff`: Display unified diffs for files needing formatting (implies `--format`).
* `-o`, `--output`: Optional destination file path to write the check report atomically.
* `--enforce-equals`: Emit canonical `=` for delimiters that canonically expect `=`.
* `--normalize-ends`: Normalize closing keywords (`END`, `end`) to `"End"` and script closures to `"EndScript"`.
* `--normalize-headers`: Collapse extra whitespace in block and script headers.
* `--normalize-equals`: Normalize spacing around `=` in key-value statements to `Key = Value`.
* `--normalize-comments`: Normalize comment prefixes (`//` or `;`) to canonical `; `.
* `--coalesce-blank-lines`: Collapse runs of multiple consecutive blank lines into a single blank line.
* `--canonical`: Enable all style normalization rules at once.

---

## 7. Fixing & Formatting Configuration Files (`lotm ini fix`)

Formats, repairs, and/or re-encodes a single `.ini`/`.inc` file or directory tree atomically in-place (or to an explicit `-o` path for a single file). When invoked without any action flag (`--format`, `--repair`, `--unsafe-fixes`, `--tidy`, `--to-utf8`, or style flags), `lotm ini fix` prints its help text and exits with code `0` without modifying disk.

```cmd
lotm ini fix "mod_workspace/data/ini" --tidy --dry-run --diff
lotm ini fix "mod_workspace/data/ini/weapon.ini" -o "weapon_fixed.ini" --format --canonical --strict
lotm ini fix "mod_workspace/data/ini" --unsafe-fixes --to-utf8
```

**Options:**
* `target`: Path to a `.ini`/`.inc` file or directory to fix (Positional; required whenever an action flag is supplied).
* `--format`: Apply lossless 4-space indentation formatting (combine with style flags for normalization).
* `--repair`: Apply safe non-destructive AST repairs (`unclosed-block`, `stray-end`, `missing-equals`, `unexpected-equals`). Without `--format` or style flags, clean files requiring no repairs are left untouched.
* `--unsafe-fixes`: Implies `--repair` and moves excess header tokens into inline `; ` comments (preserving existing comments).
* `--tidy`: Shorthand for `--canonical --repair` (applies canonical formatting and safe repairs only; never implies `--unsafe-fixes`).
* `--to-utf8`: Re-encode output as UTF-8 instead of preserving the detected `source_encoding` (when passed alone without `--format` or repairs, re-encodes legacy files without reformatting indentation).
* `--no-recursive`: Only fix `.ini`/`.inc` files directly inside `target` when `target` is a directory.
* `-o`, `--output`: Destination file path (only valid when fixing a single `.ini` or `.inc` file).
* `--strict`: Abort if structural parse errors exist when formatting without `--repair`.
* `--dry-run`: Preview how many files would change without modifying disk.
* `--diff`: Print unified diffs for files whose text changes.
* `--enforce-equals`, `--normalize-ends`, `--normalize-headers`, `--normalize-equals`, `--normalize-comments`, `--coalesce-blank-lines`, `--canonical`: Style normalization toggles matching `lotm ini check` (any style flag implies `--format`).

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

Formats and/or re-encodes a single `.str` file or directory tree atomically in-place (or to an explicit `-o` path for a single file). When invoked without any action flag (`--format`, `--to-utf8`, or style flags), `lotm strings fix` prints its help text and exits with code `0` without modifying disk.

```cmd
lotm strings fix "mod_workspace/lang" --format --dry-run --diff
lotm strings fix "mod_workspace/lang" --canonical --to-utf8
```

**Options:**
* `target`: Path to a `.str` file or directory to format (Positional; required whenever an action flag is supplied).
* `--format`: Apply lossless indentation formatting (combine with style flags for normalization).
* `--to-utf8`: Re-encode output as UTF-8 instead of preserving the detected `source_encoding` (when passed alone without `--format` or style flags, re-encodes legacy files without reformatting).
* `--no-recursive`: Only fix `.str` files directly inside `target` when `target` is a directory.
* `-o`, `--output`: Destination file path (only valid when fixing a single `.str` file).
* `--strict`: Abort if any structural parse errors exist in an input file.
* `--dry-run`: Preview how many files would change without modifying disk.
* `--diff`: Print unified diffs for files whose text changes.
* `--normalize-ends`, `--normalize-headers`, `--normalize-comments`, `--coalesce-blank-lines`, `--canonical`: Style normalization toggles matching `lotm strings check` (any style flag implies `--format`).

---

## 11. Inspecting Localization Files (`lotm strings inspect`)

Parses a `.str` localization file and prints entry counts, a sorted category frequency breakdown, and any non-strict structural errors.

```cmd
lotm strings inspect "mod_workspace/lang/lotr.str" --strict
```

**Options:**
* `file`: Path to the `.str` file to inspect (Positional, Required).
* `--strict`: Fail with a non-zero status code if the file contains structural errors.
