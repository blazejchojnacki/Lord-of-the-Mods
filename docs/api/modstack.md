# Lord-of-the-Mods
# `lotm.modstack` — Transactional Mod Deployment API

[← Back to Python API Reference](../python-api.md)

The `lotm.modstack` package provides a transactional, SQLite WAL-backed mod deployment engine for Windows NTFS, depending strictly on the Python standard library, `lotm._core` (top-level NTFS path guards and `lotm._core.hash`), `lotm._io`, and `lotm.hash`.

*(Note: This reference covers the shipped P2–P4 foundation and transactional core. Snapshot-only vanilla presets, library discovery, developer mode, `sync`, `reload`, authoring/diff helpers, and the `lotm modstack` CLI arrive in P5–P6.)*

## Constants

* **`MANIFEST_TEMPLATE_VERSION`**: Current manifest schema version (`1`).
* **`SUPPORTED_MANIFEST_TEMPLATES`**: Supported template version tuple (`(1,)`).

## `ModStack` Context-Manager API

`ModStack` is single-threaded and lock-free (matching `BigArchive` / `BigOverlay`). Read-only operations (`open`, `roots`, `list_mods`, `get_manifest`, `get_locks`, `get_disable_order`, `projected_files`, `list_revisions`, `verify`, `plan_enable`, `plan_disable`) never acquire `.modstack.lock`. Mutating operations acquire `.modstack.lock` exclusively for the duration of the call.

### Store Initialization, Opening & Recovery
* **`ModStack.init(store_directory, roots, *, cross_volume_policy=CrossVolumePolicy.ERROR, check_running_game=True) -> ModStack`**: Creates `modstack.db` (WAL, `user_version = 1`), `library/`, `archive/`, and `revisions/`. Rejects duplicate, junction-aliased, or overlapping roots; allows `store_directory` inside a target root (excluded automatically from scans) while forbidding roots inside `store_directory`.
* **`ModStack.open(store_directory, *, auto_recover=True, check_running_game=True) -> ModStack`**: Opens an existing store; when `auto_recover=True` and an interrupted `transaction_intent` or in-flight mod status exists, runs `recover()` automatically.
* **`.store_directory -> Path`**, **`.closed -> bool`**, **`.close() -> None`**, context manager (`with ModStack.open(...) as ms:`).
* **`roots() -> dict[str, Path]`** / **`set_root(root_id, filesystem_path) -> None`**: Reads or updates root mappings (`set_root` raises `DependencyLockError` if active `stack_entries` reference `root_id` and invalidates `file_status_cache` on update).
* **`recover() -> RecoveryReport`**: Executes Stage 1 (`transaction_intent` + orphan `.lotm_tmp` cleanup) and Stage 2 (`mods.status`: `'enabling'` rollback, `'disabling'` roll-forward, `'disabling_rollback'` rollback completion, `'reloading'` rollback).

### Read-Only Inspection & Planning
* **`list_mods() -> tuple[ModRecord, ...]`**
* **`get_manifest(mod_id) -> ModManifest`**
* **`get_locks(mod_id) -> tuple[str, ...]`**: Union of overriding path blockers (`operation_type != 'require'`) and active `requires_mods` dependents (sibling `REQUIRE`s never lock each other).
* **`get_disable_order(mod_id) -> tuple[str, ...]`**: Deterministic topological disable order (dependents first, `mod_id` last).
* **`projected_files(root_id="game") -> tuple[ProjectedFile, ...]`**: Effective file view combining tracked stack entries and untracked on-disk files (excluding `store_directory` internals and `REMOVE` entries, without hashing untracked files).
* **`list_revisions(mod_id=None) -> tuple[LibraryRevision, ...]`**
* **`verify(mod_id=None, *, full_hash=False, on_progress=None, is_cancelled=None) -> tuple[DriftRecord, ...]`**: Verifies top mutating `stack_entries` and all active `REQUIRE` invariants against disk (using `file_status_cache` unless `full_hash=True`).
* **`plan_enable(mod_id, *, transfer=None) -> TransactionPlan`** / **`plan_disable(mod_id) -> TransactionPlan`**: Read-only dry-run planners reporting planned actions, `REQUIRE` checks, projected files, blockers, drift records, and running-game warnings.

### Transactional Mutations & Ingestion
* **`import_mod(source_directory, *, ingest_mode="copy", on_progress=None, is_cancelled=None) -> ModRecord`**: Validates `manifest.json` and all `DEPLOY` payload hashes before ingesting into `library/<mod_id>/` as `status='disabled', origin='managed'`.
* **`remove_mod(mod_id, *, delete_revisions=False) -> None`**: Removes a disabled mod from `modstack.db` and `library/<mod_id>/`.
* **`enable(mod_id, *, transfer=None, on_progress=None, is_cancelled=None) -> ModRecord`**: Two-wave activation (Wave 1 evacuates displaced files to `archive/<mod_id>/`; Wave 2 places `DEPLOY` payloads via `hardlink`/`copy`/`move`, commits `REMOVE`s, and inserts `REQUIRE`s). Enforces `requires_mods`, active `REQUIRE` invariants, developer-mode locks, payload hashes (`DriftError`), and running-game checks; rolls back to `disabled` on mid-transaction error or cancellation.
* **`disable(mod_id, *, drift_resolutions=None, on_progress=None, is_cancelled=None) -> ModRecord`**: Pre-flight drift resolution (`SAVE` / `QUARANTINE` / `DISCARD` / `ABORT`) committed durably while `enabled`, followed by Wave 1 (`clear`) and Wave 2 (`restore` verified backups from `archive/<mod_id>/`). Rolls back via `'disabling_rollback'` to `'enabled'` on mid-transaction failure while preserving pre-flight `SAVE`/`QUARANTINE` writes.

```python
from pathlib import Path
from lotm.modstack import ModStack, TransferMode

with ModStack.init(Path("store"), {"game": Path("C:/Games/BFME2")}) as ms:
    ms.import_mod(Path("staging/MyMod"))
    ms.enable("MyMod", transfer=TransferMode.HARDLINK)
    assert ms.verify() == ()
    ms.disable("MyMod")
```

## Exceptions

All exceptions derive from `ModStackError(RuntimeError)`:

* **`ModStackError(RuntimeError)`**: Base exception for modstack operations.
  * **`UnsupportedTemplateError(ModStackError, ValueError)`**: Unsupported manifest `template` version (`template`, `supported_templates`).
  * **`ManifestValidationError(ModStackError, ValueError)`**: Invalid manifest JSON, BOM, duplicate keys, schema, path, or operation combination (`mod_id`, `path_key`).
  * **`StoreLockError(ModStackError)`**: Contention on `.modstack.lock` (`lock_holder`).
  * **`RecoveryRequiredError(ModStackError)`**: Interrupted transaction, failed inline rollback, or ambiguous recovery state (`mod_id`, `path_key`).
  * **`DependencyLockError(ModStackError)`**: Operation blocked by overriding mods, active `requires_mods` dependents, active dev-mode locks, or active root deployments (`mod_id`, `blocking_mods`, `blocking_paths`).
  * **`DevelopmentModeError(ModStackError)`**: Invalid developer-mode transition (`mod_id`, `active_development_mod_id`).
  * **`RequirementError(ModStackError)`**: Precondition or active `REQUIRE` invariant violated (`mod_id`, `root_id`, `relative_path`, `required_hash`, `actual_hash`, `blocking_mod_id`).
  * **`DriftError(ModStackError)`**: On-disk, archive, or library hash disagrees with recorded state (`root_id`, `relative_path`, `expected_hash`, `actual_hash`, `owner_mod_id`).
    * **`MutableDriftError(DriftError)`**: Drift on mutable or developer-mode files requiring explicit resolution (`records`).
  * **`TransferPolicyError(ModStackError)`**: Requested transfer mode, cross-volume policy, or snapshot-only `has_payload=0` state blocks the operation (`root_id`, `relative_path`, `requested_mode`).
  * **`FileLockError(ModStackError)`**: Win32 sharing/byte-range lock (`ERROR_SHARING_VIOLATION` = 32, `ERROR_LOCK_VIOLATION` = 33) or running-game process conflict (`filesystem_path`, `windows_error_code`).
  * **`ModStackCancelledError(ModStackError)`**: Cooperative cancellation via `is_cancelled`.

## Enumerations (`StrEnum`) & Models

* **Enums:** `FileOperationType` (`DEPLOY`, `REMOVE`, `REQUIRE`), `TransferMode` (`HARDLINK`, `COPY`, `MOVE`), `CrossVolumePolicy` (`COPY`, `MOVE`, `ERROR`), `ModStatus` (`DISABLED`, `ENABLING`, `ENABLED`, `DISABLING`, `DISABLING_ROLLBACK`, `RELOADING`), `ModOrigin` (`MANAGED`, `DISCOVERED`), `DriftResolution` (`SAVE`, `QUARANTINE`, `DISCARD`, `ABORT`), `SyncDirection` (`AUTO`, `FROM_TARGET`, `FROM_LIBRARY`).
* **Dataclasses (`@dataclass(frozen=True, slots=True)`):** `ManifestEntry`, `ModManifest` (`to_dict`, `from_dict`, `load`, `save`), `PlannedAction`, `ProjectedFile`, `DriftRecord`, `TransactionPlan`, `ModRecord`, `LibraryScanResult`, `LibraryRevision`, `SyncSummary`, `ReloadSummary`, `RecoveryReport`, `ManifestDiffResult`, `ProgressEvent`.
* **Type Aliases:** `ProgressCallback`, `CancelCallback`.

## Internal Modules

Internal submodules (not re-exported in `lotm.modstack.__all__`):
* `lotm.modstack.paths`, `lotm.modstack.filesystem`, `lotm.modstack.database`, `lotm.modstack.recovery`, `lotm.modstack.engine`.
