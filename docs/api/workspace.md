# Lord-of-the-Mods
# `lotm.workspace` — Cross-File Indexing, Tracing & Diagnostics API

[← Back to Python API Reference](../python-api.md) | [SAGE Engine Behaviour & Invariants](../sage-engine.md) | [`lotm.lua`](lua.md) | [`lotm.game_ui`](game_ui.md)

The `lotm.workspace` package indexes composite disk directories (auto-mounting top-level `*.big` and `lang/*.big` archives underneath loose files), single `.big` archives, and `BigOverlay` load-order stacks once (zero-copy memory-mapped on disk, Buffer Protocol on archives) to support `#include`/`#define` graph queries, construct and `.str` localisation usage tracing (across `.ini`/`.inc`, `.apt`/`.const` UI, and opt-in binaries), standalone `.lua` and embedded `BeginScript` indexing, launch-command load-order resolution, live overrides, incremental updates, and scoped cross-file diagnostics.

## Public Exports & Type Aliases

* **Sources & Progress:** `WorkspaceSource`, `WorkspaceEntry`, `WorkspaceInput`, `UI_EXTENSIONS`, `MAP_EXTENSIONS`, `IncludeStatus`, `WorkspaceProgress`, `WorkspacePhase`, `ProgressCallback`, `WorkspaceCancelledError`, `WorkspaceDocumentsReleasedError`
* **Launch Load-Order:** `GameLoadOrder`, `LoadLayer`, `LoadLayerKind`, `ResolvedFileEntry`, `resolve_game_load_order`
* **Preprocessor:** `PreprocessorIndex`, `IncludeReference`, `DefineDefinition`, `DefineReference`, `DefineRefContext`, `FileIndexError`, `index_preprocessor`, `find_include_references`, `find_define_references`
* **Workspace Index:** `WorkspaceIndex`, `ConstructDefinition`, `StrDefinition`, `ScriptCallSite`, `SubObjectReference`, `index_workspace`
* **Usage Tracers:** `ConstructReference`, `ConstructTraceResult`, `StrReference`, `StrTraceResult`, `UsageContext`, `trace_construct_usage`, `trace_str_usage`, `collect_all_str_references`
* **Diagnostics:** `WorkspaceDiagnosticReport`, `DuplicateConstructDiagnostic`, `DuplicateDefineDiagnostic`, `DuplicateStrDiagnostic`, `PropertyOverride`, `PatchedProperty`, `PatchedChildBlock`, `MissingConstructReference`, `MissingScriptReference`, `ScriptDiagnostic`, `ScriptReferenceKind`, `OverlayShadowDiagnostic`, `ConstructRole`, `OBJECT_TEMPLATE_CLASSES`, `REFERENCEABLE_CONSTRUCT_CLASSES`, `EXTERNAL_ENTRYPOINT_CLASSES`, `ENGINE_ROOT_CLASSES`, `CONSTRUCT_REFERENCE_PROPERTIES`, `ENGINE_RESERVED_STR_CATEGORIES`, `ENGINE_RESERVED_STR_PREFIXES`, `classify_construct_role`, `analyze_workspace`

### Type Aliases & Exceptions
* **`WorkspaceInput`**: `str | os.PathLike[str] | BigArchive | BigOverlay | Sequence[str | os.PathLike[str]]`
* **`IncludeStatus`**: `Literal["resolved", "missing", "security_violation"]`
* **`WorkspacePhase`**: `Literal["indexing", "tracing", "analyzing"]`
* **`ProgressCallback`**: `Callable[[WorkspaceProgress], bool | None]`
* **`LoadLayerKind`**: `Literal["base_archive", "lang_archive", "mod_archive", "mod_directory", "loose_directory"]`
* **`DefineRefContext`**: `Literal["statement", "block_header", "define_value", "script"]`
* **`UsageContext`**: `Literal["statement", "block_header", "define_value", "script", "ui", "map", "binary"]`
* **`ConstructRole`**: `Literal["referenceable", "external_entrypoint", "engine_root"]`
* **`ScriptReferenceKind`**: `Literal["TransitionState", "AnimationState", "Upgrade", "AudioEvent"]`
* **`WorkspaceCancelledError`** (`RuntimeError` subclass): Raised when `progress_callback` returns `False`.
* **`WorkspaceDocumentsReleasedError`** (`RuntimeError` subclass): Raised when calling `WorkspaceIndex.update_entry()`, `analyze_workspace()`, `trace_construct_usage()`, `trace_str_usage()`, `collect_all_str_references()`, or `find_define_references()` after AST documents were released via `release_documents()` or `retain_documents=False`.

---

## `WorkspaceSource` & `WorkspaceEntry`

### `WorkspaceEntry`
Immutable descriptor for a discovered `.ini`, `.inc`, `.str`, or `.lua` file:
* **`key: str`** — Normalised lowercase POSIX lookup key.
* **`path: str`** — Display path (workspace-relative POSIX path on disk, or virtual archive path).
* **`extension: str`** — Lowercase extension (`".ini"`, `".inc"`, `".str"`, or `".lua"`).
* **`disk_path: Path | None`** — Canonical on-disk `Path` when backed by a directory, else `None`.
* **`source_archive: Path | None`** — Winning `.big` archive `Path` when backed by an archive or overlay, else `None`.
* **`override_count: int`** — Number of earlier archives overridden in a `BigOverlay` (`0` otherwise).

### `WorkspaceSource`
```python
class WorkspaceSource:
    def __init__(
        self,
        source: WorkspaceInput,
        *,
        virtual_root: str | os.PathLike[str] | None = None,
        overrides: Mapping[str, bytes] | None = None,
        include_archives: bool = True,
    ) -> None
```
Unified read-only context manager over a directory, single `.big` file, open `BigArchive`, open `BigOverlay`, or ordered sequence of `.big` paths.
* **Composite Directories (`include_archives=True`):** When `source` is a directory containing top-level `*.big` or `lang/*.big` archives, `WorkspaceSource` mounts them in deterministic SAGE alphabetical order underneath loose disk files (counting loose files as one highest-priority override layer with `override_count = prev.override_count + 1`). Pass `include_archives=False` to inspect loose disk files only.
* **Live Overrides (`overrides`):** Optional mapping of normalised virtual paths to raw `bytes` taking precedence over disk and archive payloads (including virtual-only new files).
* `virtual_root` defaults to `<source>/data/ini` (on disk) or `"data/ini"` (in archives/composite directories) when present, otherwise the workspace/archive root.
* Raises `FileNotFoundError` for missing paths or explicit disk `virtual_root`, `ValueError` for an empty archive sequence, and `BigArchiveError` if a borrowed handle is closed. Automatically closes owned archive handles if initialisation fails.
* **Properties & Lifecycle**: `.entries -> tuple[WorkspaceEntry, ...]`, `.ui_entries -> tuple[WorkspaceEntry, ...]` (separate `.apt`/`.const` UI files), `.map_entries -> tuple[WorkspaceEntry, ...]` (separate `.map` files), `.mounted_archives -> tuple[Path, ...]`, `.virtual_root -> Path | str`, `.is_archive -> bool`, `.closed -> bool`, `.close() -> None`, context manager (`with WorkspaceSource(...) as ws:`).
* **Methods**:
  * `list_entries(*, extensions=WORKSPACE_EXTENSIONS, filter_pattern="*") -> list[WorkspaceEntry]`
  * `list_ui_entries(*, extensions=UI_EXTENSIONS, filter_pattern="*") -> list[WorkspaceEntry]`
  * `list_map_entries(*, extensions=MAP_EXTENSIONS, filter_pattern="*") -> list[WorkspaceEntry]`
  * `resolve_entry_path(target: str | os.PathLike[str]) -> WorkspaceEntry | None`
  * `read_bytes(entry: WorkspaceEntry) -> bytes`
  * `extract_ui_str_keys(entry: WorkspaceEntry, *, categories=None) -> list[AptStringReference]` (bounded to `MAX_UI_FILE_SIZE`)
  * `extract_map_references(entry: WorkspaceEntry, *, include_terrain=True, max_bytes=None) -> MapReferenceSet` (zero-copy fast-path scanner bounded to `MAX_MAP_UNCOMPRESSED_SIZE`)
  * `parse_ini(entry: WorkspaceEntry, *, strict: bool = False) -> ConstructFile`
  * `parse_str(entry: WorkspaceEntry, *, strict: bool = False) -> StrDocument`
  * `parse_lua(entry: WorkspaceEntry, *, strict: bool = False, allow_ini_comments: bool = False, dialect: LuaDialectInput = "4.0") -> LuaDocument`
  * `resolve_include(node: IncludeNode, current_entry: WorkspaceEntry) -> tuple[WorkspaceEntry | None, IncludeStatus, str | None]`: Delegates to native `lotm.ini.validate_include` on disk (falling back to the virtual entry map for cross-layer composite/override includes while still rejecting `IniSecurityError` chroot escapes immediately) and enforces equivalent two-stage virtual-chroot confinement on archives.

---

## Launch Command Load-Order Resolution

### `resolve_game_load_order(command, *, base_game_dir=None) -> GameLoadOrder`
```python
def resolve_game_load_order(
    command: str | Sequence[str],
    *,
    base_game_dir: str | os.PathLike[str] | None = None,
) -> GameLoadOrder
```
Parses a Windows SAGE launch command (using isolated Win32 `CommandLineToArgvW` bindings rather than POSIX `shlex`) or pre-split argv sequence, resolves `-mod` / `/mod` `.big` archives and directories, and computes the deterministic SAGE layer stack from lowest to highest priority:
1. Base directory top-level `*.big` (`"base_archive"`)
2. Base directory `lang/*.big` (`"lang_archive"`)
3. `-mod` targets in command-line order (`"mod_archive"`, `"mod_directory"`)
4. Loose files in `base_game_dir` counted as one top layer (`"loose_directory"`, pruning nested `-mod` directories)

Returns `GameLoadOrder` (`executable`, `base_game_dir`, `mod_targets`, `layers: tuple[LoadLayer, ...]`, `entries: Mapping[str, ResolvedFileEntry]`) with `.resolve(virtual_path)`, `.get_override_chain(virtual_path)`, and `.shadowed_entries()`.

---

## Preprocessor Indexing (`#include` & `#define`)

### `index_preprocessor(...) -> PreprocessorIndex`
```python
def index_preprocessor(
    source: WorkspaceInput | WorkspaceSource,
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
) -> PreprocessorIndex
```
Parses matching `.ini` and `.inc` files once into a reusable handle-free `PreprocessorIndex` (also constructible via `PreprocessorIndex.from_source(...)`).

### `PreprocessorIndex`
* **Properties**:
  * `.entries -> tuple[WorkspaceEntry, ...]`
  * `.documents -> Mapping[str, ConstructFile]` — Read-only map of normalised entry keys to parsed ASTs.
  * `.includes -> tuple[IncludeReference, ...]` — Every `#include` edge (`source_entry`, `raw_path`, `clean_path`, `resolved_entry`, `status`, `error`, `block_path`, `source_line`, `source_end_line`, `node_path`).
  * `.defines -> tuple[DefineDefinition, ...]` — Every `#define` declaration (`name`, `value`, `raw_text`, `source_entry`, `block_path`, `source_line`, `source_end_line`, `node_path`).
  * `.parse_errors -> tuple[FileIndexError, ...]` — Non-fatal parse diagnostics (`entry`, `message`, `line`, `column`).
* **Query Methods**:
  * `find_include_references(target_inc, *, transitive: bool = False) -> list[IncludeReference]`: Reverse `#include` lookup (cycle-safe BFS when `transitive=True`).
  * `get_includes_for(source_file, *, transitive: bool = False) -> list[IncludeReference]`: Forward outgoing `#include` lookup (cycle-safe BFS when `transitive=True`).
  * `get_defines_for(source_file) -> list[DefineDefinition]`: All `#define` declarations emitted by `source_file`.
  * `get_unresolved_includes() -> list[IncludeReference]`: All `#include` edges with `status != "resolved"`.
  * `find_define_definitions(symbol, *, case_sensitive: bool = False) -> list[DefineDefinition]`
  * `find_define_references(symbol, *, case_sensitive: bool = False, include_scripts: bool = True, progress_callback=None) -> list[DefineReference]`: Whole-token macro usage lookup (`symbol`, `source_entry`, `context`, `text`, `block_path`, `source_line`, `source_end_line`, `node_path`) across statements, block headers, `#define` RHS values, and optional `BeginScript` blocks while ignoring comments and quoted literals.

### One-Shot Preprocessor Helpers
Accept a raw `WorkspaceInput`, open `WorkspaceSource`, pre-built `PreprocessorIndex`, or pre-built `WorkspaceIndex`:
* **`find_include_references(source, target_inc, *, virtual_root=None, transitive=False, strict=False, filter_pattern="*", progress_callback=None, include_archives=True) -> list[IncludeReference]`**
* **`find_define_references(source, symbol, *, virtual_root=None, case_sensitive=False, include_scripts=True, strict=False, filter_pattern="*", progress_callback=None, include_archives=True) -> list[DefineReference]`**

---

## `WorkspaceIndex` & `index_workspace`

### `index_workspace(...) -> WorkspaceIndex`
```python
def index_workspace(
    source: WorkspaceInput | WorkspaceSource,
    *,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    lua_dialect: LuaDialectInput = "4.0",
    progress_callback: ProgressCallback | None = None,
    retain_documents: bool = True,
    include_archives: bool = True,
) -> WorkspaceIndex
```
Parses all matching `.ini`, `.inc`, `.str`, `.lua`, `.apt`/`.const` UI files, and `.map` reference sets (via the zero-copy fast-path scanner) once via `WorkspaceSource` into a reusable handle-free `WorkspaceIndex` (also constructible via `WorkspaceIndex.from_source(...)`). `PreprocessorIndex` remains strictly scoped to `.ini`/`.inc`. When `retain_documents=False`, ASTs are discarded immediately after metadata extraction while lookup tables remain queryable.

### `WorkspaceIndex`
* **Properties**:
  * `.entries -> tuple[WorkspaceEntry, ...]`
  * `.scoped_entries -> tuple[WorkspaceEntry, ...]` — Workspace entries matching the active `filter_pattern` in deterministic order.
  * `.ui_entries -> tuple[WorkspaceEntry, ...]` — Discovered `.apt` and `.const` UI entries.
  * `.ui_str_references -> tuple[StrReference, ...]` — Localisation references extracted from `.apt`/`.const` UI files (`context="ui"`).
  * `.map_entries -> tuple[WorkspaceEntry, ...]` — Discovered `.map` entries.
  * `.map_references -> Mapping[str, MapReferenceSet]` — Read-only `MappingProxyType` mapping normalised `.map` keys to extracted `MapReferenceSet` payloads.
  * `.map_str_references -> tuple[StrReference, ...]` — Localisation references extracted from `.map` files (`context="map"`).
  * `.disk_root -> Path | None` — Resolved workspace directory root (or `None` for archive-only sources).
  * `.filter_pattern -> str` — Active glob pattern used to build the index.
  * `.documents_released -> bool` — `True` if AST documents have been released.
  * `.preprocessor -> PreprocessorIndex`
  * `.ini_documents -> Mapping[str, ConstructFile]`
  * `.str_documents -> Mapping[str, StrDocument]`
  * `.lua_documents -> Mapping[str, LuaDocument]` — Parsed standalone `.lua` script documents.
  * `.constructs -> tuple[ConstructDefinition, ...]` — Indexed block definitions aligned with `ConstructLevel` (`property`, `delimiter`, `args`, `source_entry`, `block_path`, `is_top_level`, `source_line`, `source_end_line`, `node_path`).
  * `.str_definitions -> tuple[StrDefinition, ...]` — Indexed `.str` definitions (`key`, `category`, `identifier`, `text`, `source_entry`, `source_line`, `source_end_line`, `entry_index`).
  * `.script_calls -> tuple[ScriptCallSite, ...]` — Extracted Lua function call sites across standalone `.lua` files and embedded INI `BeginScript` blocks (`callee`, `arg_count`, `string_args`, `source_entry`, `line`, `column`, `enclosing_construct`, `block_path`, `is_embedded`).
  * `.subobject_references -> tuple[SubObjectReference, ...]` — Extracted W3D sub-object show/hide targets (`subobject_name`, `callee`, `action`, `source_entry`, `line`, `enclosing_construct`, `block_path`) from `CurDrawable*SubObject*` and `Object*SubObject*` hooks.
  * `.lua_dialect -> LuaDialect` — Resolved Lua dialect profile used during indexing.
  * `.parse_errors -> tuple[FileIndexError, ...]`
  * `.known_str_categories -> frozenset[str]` — Lowercase built-in and workspace-defined `.str` categories.
* **Query, Lifecycle & Incremental Update Methods**:
  * `get_entry(key: str) -> WorkspaceEntry | None`: Lookup by normalised path key.
  * `find_construct_definitions(name, *, block_class=None, top_level_only=True, case_sensitive=False) -> list[ConstructDefinition]`
  * `find_constructs_by_class(block_class, *, top_level_only=True) -> list[ConstructDefinition]`
  * `find_str_definitions(category_or_key, identifier=None, *, case_sensitive=False) -> list[StrDefinition]`
  * `update_entry(key: str, raw_bytes: bytes) -> None`: Exception-safe incremental re-parse and in-place index update for `.ini`, `.inc`, `.str`, `.lua`, `.apt`, `.const`, and `.map` entries preserving deterministic file ordering; raises `WorkspaceDocumentsReleasedError` if documents were released.
  * `release_documents() -> None`: Frees retained `ConstructFile`, `StrDocument`, and `LuaDocument` ASTs while keeping metadata lookup tables queryable.

---

## Construct & `.str` Usage Tracers

### `trace_construct_usage(...) -> ConstructTraceResult`
```python
def trace_construct_usage(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    name: str,
    *,
    block_class: str | None = None,
    case_sensitive: bool = False,
    include_scripts: bool = True,
    include_maps: bool = True,
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
) -> ConstructTraceResult
```
Returns a `ConstructTraceResult` (`target`, `block_class`, `definitions`, `references`) locating top-level `ConstructDefinition`s and all `ConstructReference` sites (`name`, `source_entry`, `context`, `text`, `property_key`, `enclosing_construct`, `block_path`, `source_line`, `source_end_line`, `node_path`) across `"statement"`, `"block_header"` (including `ChildObject` / `ObjectReskin` inheritance), `"define_value"`, `"script"` (both embedded `BeginScript` and standalone `.lua` call arguments when `include_scripts=True`), and `"map"` (`.map` references when `include_maps=True`) contexts while excluding comments and false-positive property keys.

### `trace_str_usage(...) -> StrTraceResult`
```python
def trace_str_usage(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    key: str,
    identifier: str | None = None,
    *,
    case_sensitive: bool = False,
    include_scripts: bool = True,
    include_ui: bool = True,
    include_maps: bool = True,
    scan_binaries: bool = False,
    binary_paths: Sequence[str | os.PathLike[str]] = (),
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
) -> StrTraceResult
```
Returns a `StrTraceResult` (`key`, `definitions`, `references`) locating `.str` `StrDefinition`s and all `StrReference` sites (`key`, `category`, `identifier`, `source_entry`, `context`, `text`, `property_key`, `enclosing_construct`, `block_path`, `source_line`, `source_end_line`, `node_path`) across `.ini`/`.inc`, `.apt`/`.const` UI (`context="ui"`), `.map` (`context="map"` when `include_maps=True`), and opt-in binaries (`context="binary"`) while ignoring URL schemes such as `URL://`.

### `collect_all_str_references(index, *, include_scripts=True, include_ui=True, include_maps=True, scan_binaries=False, binary_paths=(), progress_callback=None) -> list[StrReference]`
Scans an existing `WorkspaceIndex` once and returns every `CATEGORY:Identifier` reference across indexed `.ini`/`.inc` files, `.apt`/`.const` UI files, `.map` files (when `include_maps=True`), and opt-in binaries.

```python
from lotm.workspace import index_workspace, trace_construct_usage, trace_str_usage

ws_idx = index_workspace(["01_base.big", "02_mod.big"])

sword_trace = trace_construct_usage(ws_idx, "GondorSword", block_class="Weapon")
for ref in sword_trace.references:
    print(f"{ref.source_entry.path} ({ref.enclosing_construct}): {ref.text}")

name_trace = trace_str_usage(ws_idx, "OBJECT:GondorAragorn")
for ref in name_trace.references:
    print(f"{ref.source_entry.path} [{ref.context}]: {ref.text}")
```

---

## Cross-File Workspace Diagnostics

### `analyze_workspace(...) -> WorkspaceDiagnosticReport`
```python
def analyze_workspace(
    source_or_index: WorkspaceInput | WorkspaceSource | WorkspaceIndex,
    *,
    orphan_construct_classes: Collection[str] | None = None,
    exclude_construct_classes: Collection[str] = (),
    reference_properties: Mapping[str, str] | None = None,
    include_scripts: bool = True,
    include_ui: bool = True,
    include_maps: bool = True,
    exclude_engine_str_keys: bool = True,
    scan_binaries: bool = False,
    binary_paths: Sequence[str | os.PathLike[str]] = (),
    virtual_root: str | os.PathLike[str] | None = None,
    strict: bool = False,
    filter_pattern: str = "*",
    report_filter: str = "*",
    report_orphans: bool | None = None,
    lua_dialect: LuaDialectInput = "4.0",
    progress_callback: ProgressCallback | None = None,
    include_archives: bool = True,
) -> WorkspaceDiagnosticReport
```
Runs orphan, missing-reference, Lua script cross-reference/lint, patch-aware duplicate, and overlay shadowing diagnostics over a pre-built `WorkspaceIndex` or any `WorkspaceSource` input.
* **Single-File Scoping:** Cross-file orphan diagnostics (`orphan_includes`, `orphan_constructs`, `orphan_str_definitions`) are automatically suppressed when `index.filter_pattern != "*"` unless `report_orphans=True`. Pass `report_filter="data/ini/weapon.ini"` over a full workspace index to emit single-file diagnostics with zero false-positive cross-file orphans.
* **UI, Map, Engine Allowlist & Binary `.str` References:** `.apt`/`.const` UI references (`include_ui=True`), `.map` object and `.str` references (`include_maps=True`), curated engine-reserved `.str` keys (`exclude_engine_str_keys=True` via `ENGINE_RESERVED_STR_CATEGORIES` / `ENGINE_RESERVED_STR_PREFIXES`), and opt-in binary strings (`scan_binaries=True` / `binary_paths`) prevent false-positive `orphan_constructs` / `orphan_str_definitions` warnings. Binary-extracted strings never emit `missing_str_references`. Emitting broken `.map -> INI` references into `missing_construct_references` is planned for a future release.

### Construct Operational Roles & Reference Maps
* **`classify_construct_role(block_class: str) -> ConstructRole`**: Classifies any top-level (`L0`) INI block class as `"referenceable"`, `"external_entrypoint"`, or `"engine_root"`.
* **`REFERENCEABLE_CONSTRUCT_CLASSES`**: Default classes checked for orphaned constructs (`Armor`, `CommandButton`, `CommandSet`, `CrowdResponse`, `DamageFX`, `EmotionNugget`, `FXList`, `FXParticleSystem`, `Locomotor`, `ModifierList`, `ObjectCreationList`, `ParticleSystem`, `Science`, `SpecialPower`, `Upgrade`, `Weapon`).
* **`EXTERNAL_ENTRYPOINT_CLASSES`**: Map, script, UI, and audio entry points excluded from default orphan checks unless passed via `orphan_construct_classes` (`Object`, `ChildObject`, `ObjectReskin`, `AudioEvent`, `MappedImage`, etc.).
* **`ENGINE_ROOT_CLASSES`**: Built-in engine-loaded singletons and global registries (computed dynamically from built-in `DelimiterGroup` `L0` schemas).
* **`OBJECT_TEMPLATE_CLASSES`**: Shared object template namespace (`Object`, `ChildObject`, `ObjectReskin`).
* **`CONSTRUCT_REFERENCE_PROPERTIES`**: Default read-only mapping of single-target INI property keys (`CommandSet`, `CrowdResponse`, `DamageFX`, `FireFX`, `GrantScience`, `ModifierList`, `ProjectileTemplate`, `RequiredScience`, `SpecialPower`, `SpecialPowerTemplate`) to expected construct classes.
* **`ENGINE_RESERVED_STR_CATEGORIES`** / **`ENGINE_RESERVED_STR_PREFIXES`**: Curated allowlist of engine-owned `.str` categories (`network`, `fesl`, `wol`, `chat`, `error`, `version`, `number`, `time`, `side`) and prefixes (`rank`) exempt from `orphan_str_definitions` by default.

### `WorkspaceDiagnosticReport` & Diagnostic Records
* **Summary Properties**: `.has_errors -> bool`, `.has_issues -> bool`, `.total_issues -> int`.
* **Diagnostic Tuples**:
  * `parse_errors: tuple[FileIndexError, ...]`
  * `unresolved_includes: tuple[IncludeReference, ...]`
  * `orphan_includes: tuple[WorkspaceEntry, ...]` — `.inc` files within `index.scoped_entries` never targeted by any resolved `#include` directive.
  * `orphan_constructs: tuple[ConstructDefinition, ...]`
  * `orphan_str_definitions: tuple[StrDefinition, ...]`
  * `missing_construct_references: tuple[MissingConstructReference, ...]` — Dangling `ChildObject`/`ObjectReskin` parents and typed property targets (`expected_class`, `target_name`, `source_entry`, `context`, `text`, `property_key`, `enclosing_construct`, `block_path`, `source_line`, `source_end_line`, `node_path`).
  * `missing_str_references: tuple[StrReference, ...]`
  * `duplicate_constructs: tuple[DuplicateConstructDiagnostic, ...]` — Models SAGE incremental merge-on-redeclaration semantics (`data/ini/default/` before alphabetical paths, shared `"Object"` namespace across `Object`/`ChildObject`/`ObjectReskin`, separate registries per construct family): exposes `namespace`, `name`, `declarations`, `same_file`, `cross_file`, `effective_properties`, `overridden_properties` (`PropertyOverride`), `added_properties` (`PatchedProperty`), and `patched_child_blocks` (`PatchedChildBlock`). See [SAGE Engine Behaviour & Invariants](../sage-engine.md).
  * `duplicate_defines: tuple[DuplicateDefineDiagnostic, ...]` — Last-wins `#define` duplicates (`name`, `definitions`, `effective_value`, `value_changed`, `same_file`, `cross_file`).
  * `duplicate_str_definitions: tuple[DuplicateStrDiagnostic, ...]` — Last-wins `.str` key duplicates (`key`, `definitions`, `effective_text`, `text_changed`, `same_file`, `cross_file`).
  * `shadowed_entries: tuple[OverlayShadowDiagnostic, ...]` — Overlay or composite-directory entries within `index.scoped_entries` overriding earlier `.big` layers (`entry`, `winning_archive`, `override_count`; `winning_archive` is `None` when a loose disk file wins).
  * `missing_script_references: tuple[MissingScriptReference, ...]` — Lua hooks and `CurDrawablePrevAnimationState` comparisons referencing undefined `TransitionState` or `AnimationState`/`StateName` (scoped to the enclosing `Draw` module, falling back to workspace-wide sets for standalone `.lua`, `Draw` blocks containing `#include`, `ChildObject`/`ObjectReskin`, or patched objects), `Upgrade`, or `AudioEvent`/`Multisound` INI targets (`expected_kind`, `target_name`, `callee`, `source_entry`, `line`, `column`, `enclosing_construct`, `block_path`).
  * `script_diagnostics: tuple[ScriptDiagnostic, ...]` — Lexical, structural, strict dialect-compatibility, and SAGE API lint diagnostics across standalone `.lua` files and embedded INI `BeginScript` blocks (`source_entry`, `code`, `severity`, `message`, `line`, `column`, `enclosing_construct`, `block_path`, `is_embedded`).

```python
from lotm.workspace import analyze_workspace

report = analyze_workspace(["01_base.big", "02_mod.big"])

for dup in report.duplicate_constructs:
    print(f"{dup.namespace} {dup.name} -> effective: {dict(dup.effective_properties)}")
    for ov in dup.overridden_properties:
        print(
            f"  {ov.key}: {ov.previous_value} ({ov.previous_source.path})"
            f" -> {ov.new_value} ({ov.new_source.path})"
        )

for missing in report.missing_construct_references:
    print(
        f"Missing {missing.expected_class} '{missing.target_name}'"
        f" in {missing.source_entry.path}"
    )
```
