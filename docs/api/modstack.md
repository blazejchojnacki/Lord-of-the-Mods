# Lord-of-the-Mods
# `lotm.modstack` — Transactional Mod Deployment API

[← Back to Python API Reference](../python-api.md) | [CLI Reference (`lotm modstack`)](../cli.md#18-transactional-mod-deployment-lotm-modstack)

The `lotm.modstack` package provides a transactional, SQLite WAL-backed mod deployment engine, workflow toolkit, CLI (`lotm modstack`), and Template-1 manifest authoring and diffing suite for Windows NTFS, depending strictly on the Python standard library, `lotm._core` (top-level NTFS path guards and `lotm._core.hash`), `lotm._io`, and `lotm.hash`.

## Constants

* **`MANIFEST_TEMPLATE_VERSION`**: Current manifest schema version (`1`).
* **`SUPPORTED_MANIFEST_TEMPLATES`**: Supported template version tuple (`(1,)`).

## Template-1 Manifest Schema (`manifest.json`)

Manifests are UTF-8 JSON files without BOM; duplicate JSON keys and unknown top-level or entry keys raise `ManifestValidationError`, and any `template != 1` raises `UnsupportedTemplateError`.

* **Top-level fields:** `template` (`1`), `mod_id` (`\A[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9_-])?\Z`, reserved Windows device stems rejected), `transfer` (optional default `"hardlink"`: `"hardlink" | "copy" | "move"`), `requires_mods` (optional `[]`, case-insensitive, no self-reference or duplicates), and `files` (`"<root_id>/<relative_path>" -> entry`, cannot be `{}` when `requires_mods` is also empty).
* **Path keys:** Forward slashes only; `<root_id>` matches `\A[a-z][a-z0-9_-]{0,31}\Z` (excluding `library`, `archive`, `revisions`, `state`); every `<relative_path>` segment is validated via `lotm._core.is_unsafe_ntfs_component()`.
* **Operation matrix (`FileOperationType`):**

| `required` | `expected` | `mutable` | Operation | Semantics |
|---|---|---|---|---|
| `null` | `<16-hex>` | `false` / `true` | `DEPLOY` | Target must be absent; deploy from `library/`. |
| `<16-hex>` or `"*"` | `<16-hex>` | `false` / `true` | `DEPLOY` | Target must exist (matching hash if exact); evacuate to `archive/`, then deploy from `library/`. |
| `"?"` | `<16-hex>` | `false` / `true` | `DEPLOY` | Evacuate target to `archive/` if present; deploy from `library/` directly if absent. |
| `<16-hex>` or `"*"` | `null` | forbidden | `REMOVE` | Target must exist (matching hash if exact); evacuate to `archive/`. |
| `<16-hex>`, `"*"`, or `null` | `"="` | forbidden | `REQUIRE` | Runtime invariant asserting presence/hash or absence; zero disk writes. |

* **Transfer precedence:** `mutable: true` always deploys as `TransferMode.COPY` without `FILE_ATTRIBUTE_READONLY`. Immutable `DEPLOY` entries use the runtime `transfer` override if supplied, otherwise the manifest `transfer` (with `cross_volume_policy` fallback for cross-volume `hardlink`).

## `ModStack` Context-Manager API

`ModStack` is single-threaded and lock-free (matching `BigArchive` / `BigOverlay`). Read-only operations (`open(..., auto_recover=False)`, `roots`, `list_mods`, `list_unregistered_library_mods`, `get_manifest`, `get_locks`, `get_disable_order`, `projected_files`, `list_revisions`, `scan_library(register=False)`, `verify`, `plan_enable`, `plan_disable`, `plan_reload`) never acquire `.modstack.lock`. Mutating operations acquire `.modstack.lock` exclusively for the duration of the call.

### Store Initialization, Opening & Recovery
* **`ModStack.init(store_directory, roots, *, cross_volume_policy=CrossVolumePolicy.ERROR, check_running_game=True) -> ModStack`**: Creates `modstack.db` (WAL, `user_version = 1`), `library/`, `archive/`, and `revisions/`. Canonicalizes roots via `GetFinalPathNameByHandleW` and rejects duplicate, junction-aliased, or overlapping roots; allows `store_directory` inside a target root (excluded automatically from scans) while forbidding roots equal to or inside `store_directory`.
* **`ModStack.open(store_directory, *, auto_recover=True, check_running_game=True) -> ModStack`**: Opens an existing store without acquiring `.modstack.lock` when clean; runs `recover()` automatically if an interrupted `transaction_intent` or in-flight mod status exists and `auto_recover=True`. Pass `auto_recover=False` for strictly read-only inspection against potentially crashed or locked stores.
* **`.store_directory -> Path`**, **`.closed -> bool`**, **`.close() -> None`**, context manager (`with ModStack.open(...) as ms:`).
* **`roots() -> dict[str, Path]`** / **`set_root(root_id, filesystem_path) -> None`**: Reads or updates root mappings (`set_root` raises `DependencyLockError` while active `stack_entries` reference `root_id` and invalidates `file_status_cache` on update).
* **`recover() -> RecoveryReport`**: Runs Stage 1 (`transaction_intent` + orphan `.lotm_tmp` sweep with Option (a) store-bounded pruning) and Stage 2 (`mods.status`: `'enabling'` rollback, `'disabling'` roll-forward, `'disabling_rollback'` rollback completion, `'reloading'` unlink-before-move journaled rollback).

### Read-Only Inspection & Planning
* **`list_mods() -> tuple[ModRecord, ...]`**
* **`list_unregistered_library_mods() -> tuple[str, ...]`**: Returns sorted `library/<mod_id>/` folders containing `manifest.json` not yet registered in `mods`.
* **`get_manifest(mod_id) -> ModManifest`**
* **`get_locks(mod_id) -> tuple[str, ...]`**: Union of overriding path blockers (`operation_type != 'require'`) and active `requires_mods` dependents (sibling `REQUIRE`s never lock each other).
* **`get_disable_order(mod_id) -> tuple[str, ...]`**: Deterministic topological disable order (dependents first, `mod_id` last).
* **`projected_files(root_id="game") -> tuple[ProjectedFile, ...]`**: Effective file view combining tracked stack entries and untracked on-disk files (excluding `store_directory` internals and `REMOVE` entries, without hashing untracked files).
* **`list_revisions(mod_id=None) -> tuple[LibraryRevision, ...]`**
* **`verify(mod_id=None, *, full_hash=False, on_progress=None, is_cancelled=None) -> tuple[DriftRecord, ...]`**: Verifies top mutating `stack_entries` and every active `REQUIRE` invariant against disk (using `file_status_cache` unless `full_hash=True`).
* **`plan_enable(mod_id, *, transfer=None) -> TransactionPlan`**, **`plan_disable(mod_id) -> TransactionPlan`**, **`plan_reload(mod_id, *, source_directory=None) -> TransactionPlan`**: Read-only dry-run planners reporting planned actions, `REQUIRE` checks, projected files, blockers, drift records, and running-game warnings.

### Transactional Mutations
* **`enable(mod_id, *, transfer=None, on_progress=None, is_cancelled=None) -> ModRecord`**: Two-wave activation (Wave 1 evacuates displaced files to `archive/<mod_id>/`; Wave 2 places `DEPLOY` payloads via `hardlink`/`copy`/`move`, verifies post-transfer TOCTOU digests, commits `REMOVE`s, and inserts `REQUIRE`s). Rolls back to `disabled` on mid-transaction error or cancellation.
* **`disable(mod_id, *, drift_resolutions=None, on_progress=None, is_cancelled=None) -> ModRecord`**: Pre-flight drift resolution (`SAVE` / `QUARANTINE` / `DISCARD` / `ABORT`) committed durably while `enabled` (preserving shared-inode `HARDLINK` and single-copy `MOVE` semantics in developer mode), followed by Wave 1 (`clear`, including intruder files on `REMOVE` paths) and Wave 2 (`restore` verified backups from `archive/<mod_id>/`). Rolls back via `'disabling_rollback'` to `'enabled'` on failure while preserving pre-flight `SAVE`/`QUARANTINE` writes.
* **`set_development_mode(mod_id, enabled) -> ModRecord`**: Toggles the single global `development_mode` flag (`idx_single_development_mod`). Enabling is permitted on any `disabled` or unlocked `enabled` mod with `has_payload == 1` and clears `FILE_ATTRIBUTE_READONLY` on deployed targets and `library/` payloads (sticky across `enable()`/`disable()`). Disabling requires zero target-vs-DB drift (if enabled) and zero `library/`-vs-`manifest.json` drift, then restores `FILE_ATTRIBUTE_READONLY` on immutable files.
* **`sync(mod_id, *, direction=SyncDirection.AUTO, on_progress=None, is_cancelled=None) -> SyncSummary`**: Synchronizes `DEPLOY` edits for a developer-mode mod. When `enabled` (and unlocked), syncs target root(s), `library/<mod_id>/`, `stack_entries`, `file_status_cache`, and `manifest.json` (archiving overwritten library files as `reason='sync'` and raising `DriftError` on two-way conflicts under `SyncDirection.AUTO` or `RequirementError` on active `REQUIRE` violations). When `disabled`, rehashes `library/<mod_id>/` and updates `manifest.json`.
* **`reload(mod_id, *, source_directory=None, drift_resolutions=None, on_progress=None, is_cancelled=None) -> ReloadSummary`**: In-place transactional reload for an unlocked `enabled` mod with `development_mode == 1`. When `source_directory is None`, scans `library/<mod_id>/` against `stack_entries` (rejecting `move`-deployed entries with `TransferPolicyError`); when `source_directory` is given, diffs it against `stack_entries`, archiving overwritten/removed library files as `reason='reload_overwrite'`. Preserves `REMOVE`/`REQUIRE` entries, handles case-only renames via `normalize_path_key()`, and rolls back via `reload_backup` + `transaction_intent` on failure or cancellation.

### Lifecycle, Discovery & Revisions
* **`scan_library(*, register=True) -> LibraryScanResult`**: Validates unregistered `library/<mod_id>/` folders (`manifest.json`, matching `mod_id`, and all `DEPLOY` payload hashes). Acquires `.modstack.lock` only when `register=True`, inserting valid folders as `status='disabled', origin='discovered', has_payload=1`.
* **`import_mod(source_directory, *, ingest_mode="copy", on_progress=None, is_cancelled=None) -> ModRecord`**: Validates `manifest.json` and all `DEPLOY` payload hashes (verifying post-transfer TOCTOU digests and rejecting directories overlapping `store_directory`) before ingesting into `library/<mod_id>/` as `status='disabled', origin='managed', has_payload=1` with read-only immutable payloads. Restores moved files on mid-transfer failure under `ingest_mode="move"`.
* **`remove_mod(mod_id, *, delete_revisions=False) -> None`**: Removes a disabled mod's `library/<mod_id>/` (and optional `revisions/<mod_id>/`) tree before deleting rows from `modstack.db`.
* **`materialize_payloads(mod_id, *, on_progress=None, is_cancelled=None) -> ModRecord`**: Copies verified original files of a snapshot-only mod (`has_payload=0`) into `library/<mod_id>/`—reading from target roots when unshadowed or from the lowest-depth overriding mod's `archive/` copy when shadowed—and flips `has_payload=1`.
* **`restore_library_revision(revision_id, path_key) -> None`**: Restores a single verified revision file for a `DEPLOY` entry when the owning mod is `disabled` or the active unlocked `development_mode == 1` mod (preserving `HARDLINK`/`MOVE` semantics in dev mode and setting read-only on immutable disabled payloads), backing up replaced bytes as `reason='restore_backup'` and updating `manifest.json`.
* **`delete_revision(revision_id, path_key=None) -> int`**: Deletes a revision (or a single `path_key` within it) from disk and `modstack.db`, returning the deleted row count.
* **`prune_revisions(*, mod_id=None, keep_latest=None, older_than_utc=None) -> int`**: Removes revision directories beyond `keep_latest` per mod and/or older than ISO-8601 `older_than_utc` before deleting rows from `revisions`, returning the deleted row count.

### Presets & Authoring
* **`initiate_game(mod_id, roots, *, copy_payloads=False, allow_active_mods=False, on_progress=None, is_cancelled=None) -> ModRecord`**: Captures an existing game installation across `roots` as an active baseline mod (`status='enabled', origin='managed'`, `transfer=TransferMode.COPY`). Rejects execution if any mod is active unless `allow_active_mods=True`; defaults to zero-disk-overhead snapshot-only mode (`has_payload=0`).
* **`register_mod_from_directory(mod_id, source_directory, *, transfer=TransferMode.HARDLINK, requires_mods=(), baseline=None, default_required="?", mutable_globs=(), ingest_mode="copy", on_progress=None, is_cancelled=None) -> ModManifest`**: Authors a Template-1 manifest from `<source_directory>/<root_id>/...`, ingests payloads into `library/<mod_id>/`, and registers the mod as `status='disabled', origin='managed', has_payload=1`.
* **`capture_installed_mod(mod_id, *, transfer=TransferMode.COPY, requires_mods=(), baseline=None, selected_paths=None, mutable_globs=(), ingest_mode="copy", allow_active_mods=False, on_progress=None, is_cancelled=None) -> ModManifest`**: Captures installed files (or baseline deltas / `selected_paths`) from target roots into `library/<mod_id>/` and registers the mod as `status='disabled', origin='managed', has_payload=1`.

```python
from pathlib import Path
from lotm.modstack import ModStack, SyncDirection, TransferMode

with ModStack.init(Path("store"), {"game": Path("C:/Games/BFME2")}) as ms:
    ms.initiate_game("Vanilla", ["game"])
    ms.register_mod_from_directory(
        "MyMod",
        Path("staging/MyMod"),
        transfer=TransferMode.HARDLINK,
        baseline=ms.get_manifest("Vanilla"),
    )
    ms.enable("MyMod")
    ms.set_development_mode("MyMod", True)
    ms.sync("MyMod", direction=SyncDirection.AUTO)
    ms.set_development_mode("MyMod", False)
    assert ms.verify() == ()
```

## Standalone Diff Functions

* **`diff_snapshots(base, target, *, new_mod_id, transfer=TransferMode.HARDLINK, requires_mods=(), roots=None) -> ModManifest`**: Compares two complete `DEPLOY`-only snapshot manifests (validating matching roots unless `roots` is specified) and returns a Template-1 delta manifest.
* **`diff_mod_manifests(base, target, *, new_mod_id, baseline=None, transfer=TransferMode.HARDLINK, requires_mods=()) -> ManifestDiffResult`**: Computes a Template-1 delta manifest such that enabling `base` then `delta` yields the same effective state as enabling `target` alone. Resolves `base=REMOVE` and wildcard restorations using `baseline` when supplied, reports unresolved wildcards in `ManifestDiffResult.unresolved_wildcards`, and raises `ManifestValidationError` on contradictory `REQUIRE` transitions.

## Exceptions

All exceptions derive from `ModStackError(RuntimeError)`:

* **`ModStackError(RuntimeError)`**: Base exception for modstack operations.
  * **`UnsupportedTemplateError(ModStackError, ValueError)`**: Unsupported manifest `template` version (`template`, `supported_templates`).
  * **`ManifestValidationError(ModStackError, ValueError)`**: Invalid manifest JSON, BOM, duplicate keys, schema, path, or operation combination (`mod_id`, `path_key`).
  * **`StoreLockError(ModStackError)`**: Contention on `.modstack.lock` (`lock_holder`).
  * **`RecoveryRequiredError(ModStackError)`**: Interrupted transaction, failed inline rollback, or ambiguous recovery state (`mod_id`, `path_key`).
  * **`DependencyLockError(ModStackError)`**: Operation blocked by overriding mods, active `requires_mods` dependents, active dev-mode locks, active mods during capture/initiate, or active root deployments (`mod_id`, `blocking_mods`, `blocking_paths`).
  * **`DevelopmentModeError(ModStackError)`**: Invalid developer-mode transition (`mod_id`, `active_development_mod_id`).
  * **`RequirementError(ModStackError)`**: Precondition or active `REQUIRE` invariant violated (`mod_id`, `root_id`, `relative_path`, `required_hash`, `actual_hash`, `blocking_mod_id`).
  * **`DriftError(ModStackError)`**: On-disk, archive, revision, or library hash disagrees with recorded state, or two-way sync conflict (`root_id`, `relative_path`, `expected_hash`, `actual_hash`, `owner_mod_id`).
    * **`MutableDriftError(DriftError)`**: Drift on mutable or developer-mode files requiring explicit resolution (`records`).
  * **`TransferPolicyError(ModStackError)`**: Requested transfer mode, cross-volume policy, internal reload of `move`-deployed files, or snapshot-only `has_payload=0` state blocks the operation (`root_id`, `relative_path`, `requested_mode`).
  * **`FileLockError(ModStackError)`**: Win32 sharing/byte-range lock (`ERROR_SHARING_VIOLATION` = 32, `ERROR_LOCK_VIOLATION` = 33) or running-game process conflict (`filesystem_path`, `windows_error_code`).
  * **`ModStackCancelledError(ModStackError)`**: Cooperative cancellation via `is_cancelled`.

## Enumerations (`StrEnum`) & Models

* **Enums:** `FileOperationType` (`DEPLOY`, `REMOVE`, `REQUIRE`), `TransferMode` (`HARDLINK`, `COPY`, `MOVE`), `CrossVolumePolicy` (`COPY`, `MOVE`, `ERROR`), `ModStatus` (`DISABLED`, `ENABLING`, `ENABLED`, `DISABLING`, `DISABLING_ROLLBACK`, `RELOADING`), `ModOrigin` (`MANAGED`, `DISCOVERED`), `DriftResolution` (`SAVE`, `QUARANTINE`, `DISCARD`, `ABORT`), `SyncDirection` (`AUTO`, `FROM_TARGET`, `FROM_LIBRARY`).
* **Dataclasses (`@dataclass(frozen=True, slots=True)`):** `ManifestEntry`, `ModManifest` (`to_dict`, `from_dict`, `load`, `save`), `PlannedAction`, `ProjectedFile`, `DriftRecord`, `TransactionPlan`, `ModRecord`, `LibraryScanResult`, `LibraryRevision`, `SyncSummary`, `ReloadSummary`, `RecoveryReport`, `ManifestDiffResult`, `ProgressEvent`.
* **Type Aliases:** `ProgressCallback`, `CancelCallback`.

## Internal Modules

Internal submodules (not re-exported in `lotm.modstack.__all__`):
* `lotm.modstack.exceptions`, `lotm.modstack.models`, `lotm.modstack.paths`, `lotm.modstack.filesystem`, `lotm.modstack.database`, `lotm.modstack.recovery`, `lotm.modstack.store_ops`, `lotm.modstack.planning`, `lotm.modstack.transactions`, `lotm.modstack.snapshots`, `lotm.modstack.devmode`, `lotm.modstack.revisions`, `lotm.modstack.reload`, `lotm.modstack.authoring`, `lotm.modstack.engine`, `lotm.modstack.cli`.
