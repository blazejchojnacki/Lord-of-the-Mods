# Lord-of-the-Mods
# `lotm.modstack` — Transactional Mod Deployment API

[← Back to Python API Reference](../python-api.md)

The `lotm.modstack` package provides the acyclic foundation for transactional mod deployment on Windows NTFS, depending strictly on the Python standard library, `lotm._core` (top-level NTFS path guards and `lotm._core.hash`), `lotm._io`, and `lotm.hash`.

*(Note: This reference covers the shipped P2 foundation — exceptions, enums, data models, Template-1 `ModManifest` validation/serialization, NTFS path/filesystem primitives, `.modstack.lock`, and SQLite WAL schema. The `ModStack` transactional engine, authoring helpers, and `lotm modstack` CLI arrive in subsequent `v0.12.0` batches.)*

## Constants

* **`MANIFEST_TEMPLATE_VERSION`**: Current manifest schema version (`1`).
* **`SUPPORTED_MANIFEST_TEMPLATES`**: Supported template version tuple (`(1,)`).

## Exceptions

All exceptions derive from `ModStackError(RuntimeError)`:

* **`ModStackError(RuntimeError)`**: Base exception for modstack operations.
  * **`UnsupportedTemplateError(ModStackError, ValueError)`**: Unsupported manifest `template` version (`template`, `supported_templates`).
  * **`ManifestValidationError(ModStackError, ValueError)`**: Invalid manifest JSON, BOM, duplicate keys, schema, path, or operation combination (`mod_id`, `path_key`).
  * **`StoreLockError(ModStackError)`**: Contention on `.modstack.lock` (`lock_holder`).
  * **`RecoveryRequiredError(ModStackError)`**: Interrupted transaction or ambiguous recovery state (`mod_id`, `path_key`).
  * **`DependencyLockError(ModStackError)`**: Operation blocked by overriding mods or active `requires_mods` dependents (`mod_id`, `blocking_mods`, `blocking_paths`).
  * **`DevelopmentModeError(ModStackError)`**: Invalid developer-mode transition (`mod_id`, `active_development_mod_id`).
  * **`RequirementError(ModStackError)`**: Active `REQUIRE` invariant violated (`mod_id`, `root_id`, `relative_path`, `required_hash`, `actual_hash`, `blocking_mod_id`).
  * **`DriftError(ModStackError)`**: On-disk or library hash disagrees with recorded state (`root_id`, `relative_path`, `expected_hash`, `actual_hash`, `owner_mod_id`).
    * **`MutableDriftError(DriftError)`**: Drift on mutable or developer-mode files requiring explicit resolution (`records`).
  * **`TransferPolicyError(ModStackError)`**: Requested transfer mode violates policy (`root_id`, `relative_path`, `requested_mode`).
  * **`FileLockError(ModStackError)`**: Win32 sharing or byte-range lock violation (`ERROR_SHARING_VIOLATION` = 32, `ERROR_LOCK_VIOLATION` = 33) (`filesystem_path`, `windows_error_code`).
  * **`ModStackCancelledError(ModStackError)`**: Cooperative cancellation via `is_cancelled`.

## Enumerations (`StrEnum`)

* **`FileOperationType`**: `DEPLOY`, `REMOVE`, `REQUIRE`
* **`TransferMode`**: `HARDLINK`, `COPY`, `MOVE`
* **`CrossVolumePolicy`**: `COPY`, `MOVE`, `ERROR`
* **`ModStatus`**: `DISABLED`, `ENABLING`, `ENABLED`, `DISABLING`, `DISABLING_ROLLBACK`, `RELOADING`
* **`ModOrigin`**: `MANAGED`, `DISCOVERED`
* **`DriftResolution`**: `SAVE`, `QUARANTINE`, `DISCARD`, `ABORT`
* **`SyncDirection`**: `AUTO`, `FROM_TARGET`, `FROM_LIBRARY`

## Models & Template-1 Manifest

Frozen slotted dataclasses (`@dataclass(frozen=True, slots=True)`):

* **`ManifestEntry(root_id, relative_path, required, expected, mutable=False)`** (`path_key`, `normalized_key`, `operation_type`, `to_dict()`)
* **`ModManifest(template, mod_id, transfer, requires_mods, entries)`** (`to_dict()`, `from_dict()`, `load()`, `save()`)
  * `load()` requires UTF-8 without BOM, rejects duplicate JSON keys and unknown keys, rejects trailing newlines via `\Z`-anchored regexes, validates strictly lowercase 16-hex `xxh3_64` digests, splits `<relative_path>` on `/` before calling `lotm._core.is_unsafe_ntfs_component()`, and normalizes `>MAX_PATH` paths via Win32 `\\?\` extended-length paths.
  * `save()` writes atomically via `lotm._io.write_atomic_bytes()` using extended-length paths.
* **`PlannedAction`**, **`ProjectedFile`**, **`DriftRecord`**, **`TransactionPlan`**, **`ModRecord`**, **`LibraryScanResult`**, **`LibraryRevision`**, **`SyncSummary`**, **`ReloadSummary`**, **`RecoveryReport`**, **`ManifestDiffResult`**, **`ProgressEvent`**
* Type aliases: **`ProgressCallback`**, **`CancelCallback`**

## Internal Foundation Modules

Internal submodules (not re-exported in `lotm.modstack.__all__`):

* `lotm.modstack.paths`: Win32 `LCMapStringEx(LOCALE_NAME_INVARIANT, LCMAP_UPPERCASE, ...)` 1:1 BMP NTFS case folding, dynamic `GetFullPathNameW` / `GetFinalPathNameByHandleW` extended-length path and root canonicalization, Option (a) `store_dir`-in-root exclusion with reverse-overlap rejection, and Template-1 ID/path validators.
* `lotm.modstack.filesystem`: Isolated `ctypes.WinDLL("kernel32", use_last_error=True)` primitives — exclusive `.modstack.lock` (`StoreLock`, `OPEN_ALWAYS` + truncate, shared-read holder metadata), segment-based intermediate/leaf/boundary reparse-point guards, masked `FILE_ATTRIBUTE_READONLY` with best-effort restore on failed `unlink`/`replace`/`move`, `CreateHardLinkW`, `MoveFileExW`, Win32 `CreateFileW`/`ReadFile` single-pass `Xxh3_64Hasher` hash-on-copy with `chunk_size` bounds, cross-volume move fallback, bounded empty-directory pruning, recursive `.lotm_tmp` sweep, and running-game detection.
* `lotm.modstack.database`: Context-managed SQLite WAL helper (`ModStackDB`, `PRAGMA user_version = 1`, per-connection `foreign_keys = ON` and `busy_timeout = 5000`, `synchronous = FULL`, `COLLATE NOCASE` `mod_id`, `idx_single_inflight_mod`, `idx_single_development_mod`, and escaped `LIKE` cache invalidation).
