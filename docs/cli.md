# Lord-of-the-Mods
# Command-Line Interface (CLI)

`lotm` provides terminal commands to inspect, pack, extract, and compare EA BIG4 archives, check, fix, and inspect SAGE `.ini`/`.inc` configuration files, `.lua` script files, `.map` world data files, and `.str` localisation files, and manage transactional mod deployments with `lotm modstack`.

## 1. Quick Reference

| Command | Action |
|---|---|
| `lotm big pack <source_dir> [-o <out.big>]` | Pack a directory into a BIG4 archive |
| `lotm big unpack <archive> [-o <out_dir>] [-f <pattern>] [--safe]` | Extract an archive into a target directory |
| `lotm big diff <base.big> <target.big> [-o <patch.big>]` | Compare two archives and generate a delta patch |
| `lotm big overlay <archive1> <archive2> ...` | Emulate SAGE load-order and preview virtual file tree |
| `lotm ini check <target> [--syntax] [--skip-scripts] [--format] [--format-scripts] [--lua-version <ver>] [--arity] [--warnings] [--diff] [-o <report>] [flags]` | Read-only syntax (including embedded `BeginScript` Lua by default), arity, warning, and formatting check for `.ini`/`.inc` files or directories |
| `lotm ini fix [target] [--format] [--format-scripts] [--lua-version <ver>] [--repair] [--unsafe-fixes] [--tidy] [--to-utf8] [flags]` | Format, repair, or re-encode `.ini`/`.inc` files (prints help when invoked without action flags) |
| `lotm ini inspect <file> [--strict] [--show-warnings] [--warn-as-error]` | Display detected schemas, AST block breakdown, macro counts, and diagnostics |
| `lotm lua check <target> [--syntax] [--lint] [--format] [--diff] [--lua-version <ver>] [--allow-ini-comments] [-o <report>] [flags]` | Read-only syntax, dialect-compatibility, SAGE API lint, and formatting check for `.lua` files or directories |
| `lotm lua fix [target] [--format] [--minify] [--to-utf8] [--lua-version <ver>] [--allow-ini-comments] [flags]` | Format, minify, or re-encode `.lua` files (prints help when invoked without action flags) |
| `lotm lua inspect <file> [--strict] [--show-warnings] [--warn-as-error] [--lua-version <ver>] [--allow-ini-comments]` | Display Lua dialect, functions, call sites, SAGE API usage, and diagnostics |
| `lotm map check <target> [--no-recursive] [--max-bytes <n>]` | Read-only validation for `.map` files or directories |
| `lotm map fix [target] [--compress\|--decompress] [--replace-object OLD=NEW] [--disable-script NAME] [--enable-script NAME] [-o <out>] [--dry-run] [--max-bytes <n>]` | Compress/decompress or patch `.map` objects and scripts (prints help when invoked without action flags) |
| `lotm map inspect <target> [--no-recursive] [--chunks] [--world-info] [--objects] [--references] [--scripts] [--max-bytes <n>]` | Display `.map` structure, chunk versions, world info, objects, references, or disassembled scripts |
| `lotm modstack <subcommand> [--store <path>] [--json]` | Transactional SQLite WAL-backed mod deployment (`init`, `initiate`, `root set`, `list`, `scan`, `import`, `remove`, `backup`, `plan`, `enable`, `disable`, `dev`, `sync`, `reload`, `verify`, `recover`, `revisions`, `capture`, `diff`) |
| `lotm strings check <target> [--syntax] [--warnings] [--format] [--diff] [-o <report>] [flags]` | Read-only syntax, duplicate-key warning, and formatting check for `.str` files or directories |
| `lotm strings fix [target] [--format] [--to-utf8] [-o <out>] [--strict] [--dry-run] [--diff] [flags]` | Format or re-encode `.str` files (prints help when invoked without action flags) |
| `lotm strings inspect <file> [--strict]` | Display `.str` entry counts, category breakdown, and structural errors |
| `python -m lotm ...` | Fallback umbrella module execution |
| `lotm-big ...` | Domain alias shortcut for BIG operations |

---

## 2. Packing Archives (`lotm big pack`)

Compresses a folder structure into a `.big` archive, automatically normalising path separators, sorting the index table alphabetically for SAGE binary search compatibility, and applying EA `L219` header padding.

```cmd
lotm big pack "mod_workspace/data" -o "my_mod.big"
```

**Options:**
* `source_dir`: Directory containing source files (Positional, Required).
* `-o`, `--output`: Destination archive path (Default: `./packed_archive.big`).
* `-v`, `--verbose`: Enable detailed file-by-file packing telemetry on stdout.

---

## 3. Unpacking Archives (`lotm big unpack`)

Extracts entries from a BIG4 container while enforcing path sanitisation, amplification ratio quotas, and Win32 device checks.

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
* `--syntax`: Check for structural parse and AST validation errors (enabled by default when none of `--syntax`, `--format`, `--arity`, `--warnings`, `--diff`, or style flags are passed; validates embedded `BeginScript` Lua bodies by default).
* `--skip-scripts`: Skip validating embedded `BeginScript`/`EndScript` Lua bodies during syntax checks.
* `--format`: Check whether files match formatted output via `check_ini_format()`.
* `--arity`: Check for block header argument arity mismatches (`arity-mismatch`).
* `--warnings`: Check all style warnings (`arity-mismatch`, `missing-equals`, `unexpected-equals`).
* `--diff`: Display unified diffs for files needing formatting (implies `--format`).
* `-o`, `--output`: Optional destination file path to write the check report atomically.
* `--enforce-equals`: Emit canonical `=` for delimiters that canonically expect `=`.
* `--normalize-ends`: Normalise closing keywords (`END`, `end`) to `"End"` and script closures to `"EndScript"`.
* `--normalize-headers`: Collapse extra whitespace in block and script headers.
* `--normalize-equals`: Normalise spacing around `=` in key-value statements to `Key = Value`.
* `--normalize-comments`: Normalise comment prefixes (`//` or `;`) to canonical `; `.
* `--coalesce-blank-lines`: Collapse runs of multiple consecutive blank lines into a single blank line.
* `--format-scripts`: Format embedded `BeginScript`/`EndScript` Lua bodies using `lotm.lua` (implies `--format`).
* `--lua-version`: Target Lua dialect version for embedded `BeginScript` validation and formatting (default: `4.0`).
* `--canonical`: Enable all style normalisation rules at once (including `--format-scripts`).

---

## 7. Fixing & Formatting Configuration Files (`lotm ini fix`)

Formats, repairs, and/or re-encodes a single `.ini`/`.inc` file or directory tree atomically in-place (or to an explicit `-o` path for a single file) while preserving detected line endings (`\r\n` vs `\n`). When invoked without any action flag (`--format`, `--repair`, `--unsafe-fixes`, `--tidy`, `--to-utf8`, or style flags), `lotm ini fix` prints its help text and exits with code `0` without modifying disk.

```cmd
lotm ini fix "mod_workspace/data/ini" --tidy --dry-run --diff
lotm ini fix "mod_workspace/data/ini/weapon.ini" -o "weapon_fixed.ini" --format --canonical --strict
lotm ini fix "mod_workspace/data/ini" --unsafe-fixes --to-utf8
```

**Options:**
* `target`: Path to a `.ini`/`.inc` file or directory to fix (Positional; required whenever an action flag is supplied).
* `--format`: Apply lossless 4-space indentation formatting (combine with style flags for normalisation).
* `--repair`: Apply safe non-destructive AST repairs (`unclosed-block`, `stray-end`, `missing-equals`, `unexpected-equals`). Without `--format` or style flags, clean files requiring no repairs are left untouched.
* `--unsafe-fixes`: Implies `--repair` and moves excess header tokens into inline `; ` comments (preserving existing comments).
* `--tidy`: Shorthand for `--canonical --repair` (applies canonical formatting and safe repairs only; never implies `--unsafe-fixes`).
* `--to-utf8`: Re-encode output as UTF-8 instead of preserving the detected `source_encoding` (when passed alone without `--format` or repairs, re-encodes legacy files verbatim without altering indentation or line endings).
* `--no-recursive`: Only fix `.ini`/`.inc` files directly inside `target` when `target` is a directory.
* `-o`, `--output`: Destination file path (only valid when fixing a single `.ini` or `.inc` file).
* `--strict`: Abort if structural parse errors exist when formatting without `--repair`.
* `--dry-run`: Preview how many files would change without modifying disk.
* `--diff`: Print unified diffs for files whose text changes.
* `--enforce-equals`, `--normalize-ends`, `--normalize-headers`, `--normalize-equals`, `--normalize-comments`, `--coalesce-blank-lines`, `--format-scripts`, `--canonical`: Style normalisation toggles matching `lotm ini check` (any style flag implies `--format`; `--canonical` and `--tidy` include `--format-scripts`).
* `--lua-version`: Target Lua dialect version for embedded `BeginScript` formatting (default: `4.0`).

---

## 8. Inspecting Configuration Files (`lotm ini inspect`)

Parses a `.ini` or `.inc` configuration file and prints a structural summary report detailing the recognised starting nesting level, detected PascalCase schemas, `#define` count, `#include` count, top-level block frequency breakdown, and any non-strict errors or style warnings.

```cmd
lotm ini inspect "mod_workspace/data/ini/object/gondor/aragorn.ini" --show-warnings
```

**Options:**
* `file`: Path to the `.ini` or `.inc` file to inspect (Positional, Required).
* `--strict`: Fail with a non-zero status code if the file contains structural errors.
* `--show-warnings`: Display style warnings detected while parsing the file.
* `--warn-as-error`: Display style warnings and fail with a non-zero status code if any are present.

---

## 9. Checking Localisation Files (`lotm strings check`)

Runs a strictly read-only syntax, warning, and/or formatting check on a single `.str` file or directory tree. Exits with code `0` when all checked files are clean and code `1` when syntax errors, warnings, or formatting changes are detected.

```cmd
lotm strings check "mod_workspace/lang" --syntax --warnings --format --canonical --diff
```

**Options:**
* `target`: Path to a `.str` file or directory to check (Positional, Required).
* `--no-recursive`: Only check `.str` files directly inside `target` when `target` is a directory.
* `--syntax`: Check for structural and `<Category>:<Identifier>` header errors (enabled by default unless only format or warning flags are passed).
* `--warnings`: Check for localisation warnings reported by `StrDocument.validate()` (such as duplicate keys).
* `--format`: Check whether files match formatted output.
* `--diff`: Print unified diffs for files that would be reformatted (implies `--format`).
* `-o`, `--output`: Optional destination file path to write the check report atomically.
* `--normalize-ends`: Normalise closing keywords (`END`, `end`) to `"End"`.
* `--normalize-headers`: Collapse redundant whitespace in entry category and identifier headers.
* `--normalize-comments`: Normalise comment prefixes (`//` or `;`) to canonical `; `.
* `--coalesce-blank-lines`: Collapse runs of multiple consecutive blank lines into a single blank line.
* `--canonical`: Enable all `.str` style normalisation rules at once.

---

## 10. Formatting Localisation Files (`lotm strings fix`)

Formats and/or re-encodes a single `.str` file or directory tree atomically in-place (or to an explicit `-o` path for a single file) while preserving detected line endings (`\r\n` vs `\n`). When invoked without any action flag (`--format`, `--to-utf8`, or style flags), `lotm strings fix` prints its help text and exits with code `0` without modifying disk.

```cmd
lotm strings fix "mod_workspace/lang" --format --dry-run --diff
lotm strings fix "mod_workspace/lang" --canonical --to-utf8
```

**Options:**
* `target`: Path to a `.str` file or directory to format (Positional; required whenever an action flag is supplied).
* `--format`: Apply lossless indentation formatting (combine with style flags for normalisation).
* `--to-utf8`: Re-encode output as UTF-8 instead of preserving the detected `source_encoding` (when passed alone without `--format` or style flags, re-encodes legacy files verbatim without altering indentation or line endings).
* `--no-recursive`: Only fix `.str` files directly inside `target` when `target` is a directory.
* `-o`, `--output`: Destination file path (only valid when fixing a single `.str` file).
* `--strict`: Abort if any structural parse errors exist in an input file.
* `--dry-run`: Preview how many files would change without modifying disk.
* `--diff`: Print unified diffs for files whose text changes.
* `--normalize-ends`, `--normalize-headers`, `--normalize-comments`, `--coalesce-blank-lines`, `--canonical`: Style normalisation toggles matching `lotm strings check` (any style flag implies `--format`).

---

## 11. Inspecting Localisation Files (`lotm strings inspect`)

Parses a `.str` localisation file and prints entry counts, a sorted category frequency breakdown, and any non-strict structural errors.

```cmd
lotm strings inspect "mod_workspace/lang/lotr.str" --strict
```

**Options:**
* `file`: Path to the `.str` file to inspect (Positional, Required).
* `--strict`: Fail with a non-zero status code if the file contains structural errors.

---

## 12. Checking Lua Scripts (`lotm lua check`)

Runs a strictly read-only syntax, dialect-compatibility, static SAGE API lint, and/or formatting check on a single `.lua` file or directory tree. Exits with code `0` when all checked files are clean and code `1` when any enabled check reports findings.

```powershell
lotm lua check "mod_workspace/data/scripts" --syntax --lint --format --canonical --diff --lua-version 4.0
```

**Options:**
* `target`: Path to a `.lua` file or directory to check (Positional, Required).
* `--no-recursive`: Only check `.lua` files directly inside `target` when `target` is a directory.
* `--syntax`: Check lexical, structural, and strict dialect-compatibility errors (enabled by default when none of `--syntax`, `--lint`, `--format`, `--diff`, or style flags are passed).
* `--lint`: Run static analysis and SAGE engine API checks (warnings and errors).
* `--format`: Check whether files match formatted output via `check_lua_format()`.
* `--diff`: Display unified diffs for files needing formatting (implies `--format`).
* `-o`, `--output`: Optional destination file path to write the check report atomically.
* `--lua-version`: Target Lua dialect version (default: `4.0`, aliases: `4.0.1`, `lua40`, `bfme`, `bfme2`, `rotwk`).
* `--allow-ini-comments`: Treat `;` and `//` outside strings as SAGE INI line comments.
* `--no-expand-blocks`: Preserve valid single-line control blocks on one line instead of expanding.
* `--no-operator-spacing`: Preserve original horizontal spacing around operators and punctuation.
* `--normalize-comments`: Normalise spacing after comment markers (`--`, `;`, `//`).
* `--coalesce-blank-lines`: Collapse runs of multiple consecutive blank lines into a single blank line.
* `--canonical`: Enable all Lua style normalisation rules at once.

---

## 13. Formatting & Minifying Lua Scripts (`lotm lua fix`)

Formats, minifies, and/or re-encodes a single `.lua` file or directory tree atomically in-place (or to an explicit `-o` path for a single file) while preserving detected line endings (`\r\n` vs `\n`). When invoked without any action flag (`--format`, `--minify`, `--to-utf8`, or style flags), `lotm lua fix` prints its help text and exits with code `0` without modifying disk.

```powershell
lotm lua fix "mod_workspace/data/scripts" --canonical --dry-run --diff
lotm lua fix "mod_workspace/data/scripts/scripts.lua" --minify -o "release/scripts.lua"
```

**Options:**
* `target`: Path to a `.lua` file or directory to fix (Positional; required whenever an action flag is supplied).
* `--format`: Apply deterministic Lua formatting.
* `--minify`: Strip comments and non-semantic whitespace for compact release packing (cannot be combined with `--format` or style flags).
* `--to-utf8`: Re-encode output as UTF-8 instead of preserving the detected `source_encoding` (when passed alone, preserves original text and line endings verbatim).
* `--no-recursive`: Only fix `.lua` files directly inside `target` when `target` is a directory.
* `-o`, `--output`: Destination file path (only valid when fixing a single `.lua` file).
* `--strict`: Abort on lexical, structural, or dialect-compatibility errors.
* `--dry-run`: Preview changes without modifying files on disk.
* `--diff`: Print unified diffs for files whose text changes.
* `--lua-version`, `--allow-ini-comments`, `--no-expand-blocks`, `--no-operator-spacing`, `--normalize-comments`, `--coalesce-blank-lines`, `--canonical`: Dialect and formatting toggles matching `lotm lua check`.

---

## 14. Inspecting Lua Scripts (`lotm lua inspect`)

Parses a `.lua` file and prints its detected encoding, active Lua dialect, declared functions, call-site count, SAGE engine API call frequencies, and any errors or lint warnings.

```powershell
lotm lua inspect "mod_workspace/data/scripts/scripts.lua" --show-warnings --lua-version 4.0
```

**Options:**
* `file`: Path to the `.lua` file to inspect (Positional, Required).
* `--strict`: Fail with a non-zero status code if syntax or dialect errors exist.
* `--show-warnings`: Display static lint and SAGE API warnings.
* `--warn-as-error`: Display warnings and fail with a non-zero status code if any are present.
* `--allow-ini-comments`: Treat `;` and `//` outside strings as SAGE INI line comments.
* `--lua-version`: Target Lua dialect version (default: `4.0`).

---

## 15. Validating Maps (`lotm map check`)

Validates a single `.map` file or directory tree in strictly read-only mode, checking `EAR\0` RefPack streams, `CkMp` framing, standard world/script/terrain chunks, and security bounds.

```powershell
lotm map check "mod_workspace/maps" --max-bytes 134217728
```

**Options:**
* `target`: Path to a `.map` file or directory (Positional, Required).
* `--no-recursive`: Only check `.map` files directly inside `target`.
* `--max-bytes`: Optional maximum allowed compressed/uncompressed map byte size (`1..268435456`).

---

## 16. Patching & Converting Maps (`lotm map fix`)

Applies explicit transformations atomically in-place (or to `-o <out>`). When invoked without any action flag (`--compress`, `--decompress`, `--replace-object`, `--disable-script`, `--enable-script`), prints help text and exits with code `0` without modifying disk.

```powershell
lotm map fix "maps/mymap.map" --decompress --dry-run
lotm map fix "maps/mymap.map" --compress --replace-object "OldTree=NewTree" --disable-script "DebugIntro" -o "out/mymap.map"
```

**Options:**
* `target`: Path to the target `.map` file (Positional; required when an action flag is supplied).
* `--compress` / `--decompress`: Mutually exclusive output format switches (`EAR\0` RefPack vs. raw `CkMp`).
* `--replace-object OLD=NEW`: Replace matching placed object template names in `ObjectsList` (repeatable).
* `--disable-script NAME` / `--enable-script NAME`: Set `is_active` on matching script names recursively across nested `ScriptGroup` trees (repeatable; conflicting names fail).
* `-o`, `--output`: Destination `.map` path (defaults to atomic in-place update).
* `--dry-run`: Report planned edits without writing any file.
* `--max-bytes`: Optional maximum allowed map byte size (`1..268435456`).

---

## 17. Inspecting Maps (`lotm map inspect`)

Displays structural metadata for a `.map` file or directory summary, with optional chunk, `WorldInfo`, object template, asset reference, and script disassembly views.

```powershell
lotm map inspect "maps/mymap.map" --chunks --world-info --objects --references --scripts
```

**Options:**
* `target`: Path to a `.map` file or directory (Positional, Required).
* `--no-recursive`: Only inspect `.map` files directly inside `target` when inspecting a directory.
* `--chunks`: List top-level `CkMp` chunks, versions, sizes, and child counts.
* `--world-info`: Print decoded `WorldInfo` `Dict` entries.
* `--objects`: Print placed object template counts.
* `--references`: Extract and print cross-file asset references (`Object`, `Terrain`, `Audio`, `Upgrade`, `Science`, `SpecialPower`, `STR`).
* `--scripts`: Disassemble `PlayerScriptsList` scripts.
* `--max-bytes`: Optional maximum allowed map byte size (`1..268435456`).

---

## 18. Transactional Mod Deployment (`lotm modstack`)

Manages SQLite WAL-backed transactional mod deployments, snapshot-only vanilla baselines, library discovery, single global developer mode, `sync`, `reload`, crash recovery, revisions, and Template-1 manifest authoring/diffing. See [`lotm.modstack` API Reference](api/modstack.md) for the programmatic contract.

**Common Options (accepted on every subcommand):**
* `--store PATH`: Store directory path (fallback: `LOTM_MODSTACK_STORE` environment variable, then `./.lotm-modstack`; empty/whitespace paths are rejected).
* `--json`: Emit structured JSON output to `stdout`. On runtime or domain errors, emits `{"ok": false, "error": {"type": ..., "message": ...}}` to `stdout` and exits with code `1` (usage errors from `argparse` still exit with code `2` on `stderr`).

Read-only and dry-run commands (`list`, `plan`, `verify`, `scan --dry-run`, `reload` without `--update`, and `revisions` listing) open the store with `auto_recover=False` and never acquire `.modstack.lock` or mutate crashed stores.

### Quick-Start Preset (`initiate --game`)

```powershell
lotm modstack initiate --game "C:\Games\BFME2" --store "C:\Games\BFME2\.lotm-modstack"
lotm modstack import "staging\MyMod" --store "C:\Games\BFME2\.lotm-modstack"
lotm modstack plan enable MyMod --store "C:\Games\BFME2\.lotm-modstack"
lotm modstack enable MyMod --store "C:\Games\BFME2\.lotm-modstack"
lotm modstack verify --store "C:\Games\BFME2\.lotm-modstack"
```

### Subcommands

| Subcommand | Description | Key Flags |
|---|---|---|
| `lotm modstack init` | Initialize store (`modstack.db`, `library/`, `archive/`, `revisions/`) | `--root ID=PATH` (repeatable), `--cross-volume copy\|move\|error` |
| `lotm modstack initiate` | Preset: configure `game` / extra roots (initializing store if needed) and create a snapshot-only vanilla baseline mod (`has_payload=0`) | `--game PATH`, `--mod-id ID` (default: `Vanilla`), `--root ID=PATH` (repeatable), `--copy-payloads`, `--allow-active-mods`, `--no-game-check` |
| `lotm modstack root set ID PATH` | Add or update a root mapping (blocked while active deployments exist on `ID`) | `--store`, `--json` |
| `lotm modstack list` | List registered mods (`origin`, `has_payload`, status, dev mode, locks) and unregistered `library/` folders | `--active-only` |
| `lotm modstack scan` | Inspect or register manually dropped `library/<mod_id>/` folders (`origin='discovered'`) | `--dry-run` |
| `lotm modstack import DIR` | Validate and ingest an existing Template-1 mod directory (`origin='managed'`) | `--move` |
| `lotm modstack remove MOD_ID` | Remove a disabled mod from DB and `library/` | `--delete-revisions` |
| `lotm modstack backup MOD_ID` | Materialize verified payloads into `library/<mod_id>/` for a snapshot-only mod | `--no-game-check` |
| `lotm modstack plan ACTION MOD_ID` | Dry-run `enable`, `disable`, or `reload` (actions, locks, drift, warnings) | `--transfer hardlink\|copy\|move` (`enable`), `--source DIR` (`reload`), `--no-game-check` |
| `lotm modstack enable MOD_ID` | Validate preconditions/ancestors/hashes and activate mod | `--transfer hardlink\|copy\|move`, `--no-game-check` |
| `lotm modstack disable MOD_ID` | Check locks/drift and deactivate mod | `--on-drift ask\|save\|quarantine\|discard\|abort`, `--no-game-check` |
| `lotm modstack dev MOD_ID on\|off` | Toggle single global developer mode | `--no-game-check` |
| `lotm modstack sync MOD_ID` | Synchronize modified files/hashes for the developer-mode mod | `--direction auto\|from-target\|from-library`, `--no-game-check` |
| `lotm modstack reload MOD_ID` | Dev-mode only: prints pending changes and cancels by default; `--update` applies changes and rewrites `manifest.json` | `--update`, `--source DIR`, `--on-drift ask\|save\|quarantine\|discard\|abort`, `--no-game-check` |
| `lotm modstack verify [MOD_ID]` | Verify on-disk hashes and active `REQUIRE` invariants (exits `1` on drift) | `--full-hash` |
| `lotm modstack recover` | Reconcile interrupted `transaction_intent` or in-flight `mods.status` | `--store`, `--json` |
| `lotm modstack revisions [MOD_ID]` | List, restore, delete, or prune `revisions/` (positional `MOD_ID` cannot be combined with `--restore` or `--delete`) | `--restore REV_ID PATH_KEY`, `--delete REV_ID` (`--path-key PATH_KEY`), `--prune`, `--keep-latest N`, `--older-than ISO`, `--no-game-check` |
| `lotm modstack capture MOD_ID` | Create a managed mod from a staging directory or already-installed game | `--from-dir DIR`, `--baseline FILE`, `--requires MOD_ID`, `--select PATH`, `--transfer`, `--default-required ?\|null\|*`, `--mutable GLOB`, `--move`, `--allow-active-mods`, `--no-game-check` |
| `lotm modstack diff BASE TARGET` | Diff two snapshot manifests or two mod manifests | `--mode snapshot\|manifest`, `--baseline FILE`, `--mod-id ID`, `--transfer`, `--requires MOD_ID`, `--root ROOT_ID`, `--out FILE` |

### Developer-Mode Workflow Example

```powershell
lotm modstack dev MyMod on
lotm modstack sync MyMod --direction auto
lotm modstack reload MyMod
lotm modstack reload MyMod --update
lotm modstack dev MyMod off
```
