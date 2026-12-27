# Lord-of-the-Mods
# SAGE Engine Behavior & Invariants

This reference documents the Electronic Arts **SAGE Engine** (*The Battle for Middle-earth*, *BFME2*, *RotWK*) runtime behaviors, loading rules, and format invariants that govern how `lotm.big`, `lotm.ini`, `lotm.lua`, `lotm.strings`, `lotm.pipeline`, and `lotm.workspace` parse, serialize, and diagnose mod assets.

---

## 1. BIG4 Archive Load Order & Binary Invariants

* **Alphabetical Mount Order (Last-Wins File Tree):** At startup, the SAGE engine mounts `.big` archives in deterministic load order. When multiple archives contain the same virtual file path (matched case-insensitively with normalized separators), the file from the **last** mounted archive wins. `lotm.big.BigOverlay` emulates this exact virtual file tree.
* **Case-Sensitive ASCII Index Table:** Inside each physical `.big` archive, the game executable locates entries via binary search (`bsearch` using `strcmp`) over the raw index table. Consequently, physical index entries written by `BigPacker` **must** be sorted in case-sensitive ASCII order even though runtime/virtual lookups (`BigArchive.read_entry`, `BigOverlay.resolve`) are case-insensitive.
* **Backward Slash Separators (`\`):** EA BIG4 archives strictly serialize internal virtual paths using Windows backslashes (`\`). `BigPacker` normalizes all forward slashes (`/`) to `\` before writing archive headers.
* **Header Padding & 32-Bit Bounds:** Official SAGE archives pad headers with the 8-byte build tag `"L219\0\0\0\0"`. All entry offsets, entry sizes, and total archive sizes are stored as 32-bit integers, imposing a hard 4 GiB archive limit.

---

## 2. INI File Discovery & Incremental Patching

### 2.1 Load Order (`default/` First, Then Alphabetical)
When the SAGE engine loads configuration trees (driven by `LoadSubsystem` declarations and directory scans):
1. Baseline defaults under `data/ini/default/` are loaded before standard `data/ini/` definitions.
2. Within a directory tree, files are processed in deterministic case-insensitive alphabetical path order (matching NTFS enumeration).
3. Within each file, declarations are evaluated sequentially from top to bottom.

### 2.2 Merge-on-Redeclaration (Incremental Patching)
Unlike file-level `.big` overrides—where a later archive completely replaces an earlier file—**redeclaring an existing INI construct patches the earlier definition incrementally rather than discarding it**.

When the engine encounters a second declaration for the same construct (e.g., `Object Something`), it retains all properties already set by the first declaration and overwrites only the properties re-specified by the later declaration, while adding any newly introduced properties or modules.

**Worked Example:**

Suppose `a.ini` is loaded before `z.ini`:

```ini
; a.ini
Object Something
    Side = inert
    Property1 = yes
End
```

```ini
; z.ini
Object Something
    Side = good
End
```

The resulting effective `Object Something` in the SAGE engine is:

```ini
Object Something
    Side = good
    Property1 = yes
End
```

* `Side` was **overridden** (`inert` -> `good`) by `z.ini`.
* `Property1` was **preserved** from `a.ini`.

`lotm.workspace` duplicate diagnostics model this incremental patching explicitly—computing effective merged properties, overridden keys, newly added properties, and patched child blocks across the read-ordered declaration chain rather than treating redeclarations as simple full-object replacements.

### 2.3 Construct Namespaces & Inheritance
* **Shared Object Template Namespace:** `Object`, `ChildObject`, and `ObjectReskin` all register entries in the same object template namespace.
  * `ChildObject Derived Base` and `ObjectReskin Reskin Base` declare a **new** template (`Derived` / `Reskin`) inheriting from `Base`; they do **not** patch `Base`.
  * Redeclaring the same template name across `Object`, `ChildObject`, or `ObjectReskin` targets the same template entry.
* **Separate Construct Registries:** Distinct construct families maintain separate registries. For example, `Object GondorSword` and `Weapon GondorSword` coexist without colliding, so duplicate detection keys constructs by `(namespace/block_class, name)`.
* **Non-Stackable Module Wrappers:** Inside `Object` / `ChildObject` definitions, `AddModule`, `ReplaceModule`, and `InheritableModule` act as optional single-level wrappers around module blocks (`Draw =`, `Body =`, `Behavior =`, etc.) and cannot be nested inside one another.

### 2.4 Operational Roles of Top-Level Constructs
For cross-reference and orphan diagnostics, top-level (`L0`) INI classes fall into three categories:
* **Referenceable Constructs:** Blocks created primarily to be referenced by name from other INI definitions (`Weapon`, `Armor`, `Upgrade`, `FXList`, `FXParticleSystem`, `ParticleSystem`, `ObjectCreationList`, `CommandSet`, `CommandButton`, `Locomotor`, `SpecialPower`, `Science`, `ModifierList`, `DamageFX`, `EmotionNugget`, `CrowdResponse`).
* **External Entry Points:** Blocks frequently referenced outside `.ini` files—such as `.map` placements, Lua/map scripts, UI `.apt` assets, or audio triggers (`Object`, `ChildObject`, `ObjectReskin`, `AudioEvent`, `Multisound`, `StreamedSound`, `AmbientStream`, `DialogEvent`, `MusicTrack`, `MappedImage`, `Animation`, `Video`, `CrateData`, `StanceTemplate`).
* **Engine-Loaded Singletons & Global Registries:** Nameless singleton blocks (`GameData`, `AIData`, `AudioSettings`, `InGameUI`, `StrategicHUD`, `Pathfinder`, `Mouse`, `Weather`, etc.) and engine-enumerated global registries (`PlayerTemplate`, `PlayerAIType`, `CommandMap`, `ControlBarScheme`, `Terrain`, `Road`, `Bridge`, `WaterSet`, `ExperienceLevel`, `Rank`, `LinearCampaign`, `LivingWorld*`, `AutoResolve*`, `LoadSubsystem`, `WebpageURL`, `HouseColor`, `MultiplayerColor`, etc.).

---

## 3. Preprocessor, Syntax & Encoding Quirks

* **`#include` Resolution:** Preprocessor `#include` paths resolve in two stages: first relative to the **including file's directory**, and if not found there, relative to the virtual **`data/ini` root**. `lotm` enforces strict virtual-root chroot confinement (`validate_include`) to block `../` traversal escapes.
* **`#define` Macro Precedence:** Unlike INI construct patching, `#define` macros use **last-wins** replacement: a later `#define SYMBOL <new_value>` supersedes earlier definitions of `SYMBOL`.
* **Comments & URLs:** Both `;` and `//` start line comments outside double-quoted strings, except when `//` is immediately preceded by `:` (preserving unquoted URLs such as `http://` in `WebpageURL`). Escaped quotes (`\"`) inside string literals do not close the string.
* **Structured-Value Delimiters & Closures:** Some blocks open via `<key> = <delimiter>` rules (notably `= OVERRIDE` and `= FCurve`), and closing `End` keywords are matched case-insensitively (`End`, `END`, `end`).
* **Embedded Lua 4.0 (`BeginScript ... EndScript`):** BFME2 and RotWK embed **Lua 4.0 (4.0.1)** (not Lua 5.0+). Inline scripts are parsed opaquely by the INI structural parser so Lua `end` keywords never close enclosing INI blocks. Because the SAGE INI reader strips `;` and `//` comments before passing the body to Lua 4.0, retail scripts routinely mix INI comments (`;`, `//`) with Lua 4.0 line comments (`--`). Lua 5.0+ syntax — including `--[[...]]` block comments, `[=[...]=]` long brackets, `#t`, binary `%`, `local function`, `0x` hex literals, `//` floor division, `goto`, and generic `for ... in pairs(...)` — is rejected by the engine (while Lua 4.0 `%upvalue` syntax and 2-variable `for k, v in tbl do` loops are valid). See [`docs/lua-support.md`](lua-support.md) for the complete Lua 4.0 compatibility guide.
* **Legacy Encodings:** Retail BFME/BFME2/RotWK `.ini`, `.inc`, and `.str` files frequently contain UTF-8 BOMs or legacy **Windows-1252 / Latin-1** bytes (smart quotes, accented letters, Euro symbols). `lotm` strips UTF-8 BOMs and transparently transcodes non-UTF-8 inputs from Windows-1252.

---

## 4. `.str` Localization Dictionaries

* **Flat Structure:** `.str` files contain top-level `CATEGORY:Identifier` entries closed with `End`, holding double-quoted localized text strings (`\"` for embedded quotes and literal `\n` escape sequences for in-game line breaks). Every entry header must include `:` and a non-empty identifier.
* **Last-Wins Override Semantics:** When the same localization key appears multiple times within a file or across overlay layers, the **last** definition wins.

---

## 5. Legacy 32-Bit Engine Limits & Safety Guards

To prevent crashes and buffer overflows in the 32-bit SAGE executable (and defend modding tools against untrusted inputs), `lotm` enforces:
* **Identifier Buffer Limits:** Maximum 256 bytes for block classes/names (`SAGE_MAX_BLOCK_NAME_LEN`) and 512 bytes for identifiers (`SAGE_MAX_IDENTIFIER_LEN`).
* **Parser Bounds:** Maximum INI block nesting depth of 16 (`MAX_INI_DEPTH`), maximum Lua nesting depth of 32 (`MAX_LUA_DEPTH`), and maximum single configuration/script file size of 64 MiB (`MAX_INI_FILE_SIZE` / `MAX_LUA_SCRIPT_SIZE`).
* **Archive & Path Hardening:** Extraction blocks Zip-Slip traversals, directory symlinks, NTFS Alternate Data Streams (`:`), Win32 namespace prefixes (`\\?\`, `\\.\`, `\??\`), drive-relative paths (`C:file.txt`), reserved DOS device names (`CON`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`), and Zip-Bomb amplification exceeding 20x.
* **`.map` Limits & Row Origin:** EA SAGE `.map` processing enforces `MAX_MAP_COMPRESSED_SIZE` (128 MiB), `MAX_MAP_UNCOMPRESSED_SIZE` (256 MiB), `MAX_MAP_AMPLIFICATION_RATIO` (64x with a 16 MiB floor), `MAX_MAP_CHUNK_DEPTH` (32), `MAX_MAP_TOC_ENTRIES` (65,536), `MAX_MAP_TOC_ID` (`0x00FFFFFF`, 24-bit packed-key limit), and `MAX_BLEND_TEXTURE_CLASSES` (4,096). Heightmap and terrain grids are stored **south-to-north** (`y = 0` is the southern edge), so `lotm.map` renderers and raw-sequence heightmap exports default to `flip_y=True` to produce north-up images.
