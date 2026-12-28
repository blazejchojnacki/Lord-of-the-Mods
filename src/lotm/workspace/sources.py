"""
@file src/lotm/workspace/sources.py
@brief Unified read-only workspace and archive source adapter with virtual-root #include resolution.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self, TypeAlias

from lotm._core import big as _big
from lotm.big._paths import _normalize_entry_path
from lotm.game_ui import (
    MAX_UI_FILE_SIZE,
    AptStringReference,
    extract_apt_str_keys,
    extract_apt_str_keys_from_file,
)
from lotm.game_ui import (
    SUPPORTED_EXTENSIONS as _UI_SUPPORTED_EXTENSIONS,
)
from lotm.ini import (
    SUPPORTED_EXTENSIONS as INI_EXTENSIONS,
)
from lotm.ini import (
    ConstructFile,
    IncludeNode,
    IniParseError,
    IniSecurityError,
    parse_ini,
    validate_include,
)
from lotm.lua import (
    DEFAULT_LUA_VERSION,
    LuaDialectInput,
    LuaDocument,
    parse_lua,
)
from lotm.lua import (
    SUPPORTED_EXTENSIONS as LUA_EXTENSIONS,
)
from lotm.map import (
    MAX_MAP_UNCOMPRESSED_SIZE,
    MapReferenceSet,
)
from lotm.map import (
    extract_map_references as _extract_map_references,
)
from lotm.map.parser import _validate_max_bytes as _validate_map_max_bytes
from lotm.strings import (
    SUPPORTED_EXTENSIONS as STR_EXTENSIONS,
)
from lotm.strings import (
    StrDocument,
    parse_str,
)

WORKSPACE_EXTENSIONS: tuple[str, ...] = (
    *INI_EXTENSIONS,
    *STR_EXTENSIONS,
    *LUA_EXTENSIONS,
)
UI_EXTENSIONS: tuple[str, ...] = _UI_SUPPORTED_EXTENSIONS
MAP_EXTENSIONS: tuple[str, ...] = (".map",)

WorkspaceInput: TypeAlias = (
    str
    | os.PathLike[str]
    | _big.BigArchive
    | _big.BigOverlay
    | Sequence[str | os.PathLike[str]]
)
IncludeStatus: TypeAlias = Literal["resolved", "missing", "security_violation"]
WorkspacePhase: TypeAlias = Literal["indexing", "tracing", "analyzing"]


class WorkspaceCancelledError(RuntimeError):
    """Raised when a workspace operation is cancelled by its progress callback."""


class WorkspaceDocumentsReleasedError(RuntimeError):
    """Raised when an operation requires retained AST documents that were released."""


@dataclass(frozen=True)
class WorkspaceProgress:
    """
    Granular progress telemetry emitted during workspace indexing, tracing, and analysis.

    Attributes
    ----------
    current_file : str
        Virtual or workspace-relative path of the file currently being processed.
    files_processed : int
        Number of files processed so far in the active phase.
    total_files : int
        Total number of files scheduled for the active phase.
    phase : Literal["indexing", "tracing", "analyzing"]
        Active workspace pipeline phase.
    """

    current_file: str
    files_processed: int
    total_files: int
    phase: WorkspacePhase


ProgressCallback: TypeAlias = Callable[[WorkspaceProgress], bool | None]


def _report_progress(
    callback: ProgressCallback | None,
    *,
    current_file: str,
    files_processed: int,
    total_files: int,
    phase: WorkspacePhase,
) -> None:
    """Invoke `callback` with a `WorkspaceProgress` snapshot and cancel if it returns `False`."""
    if callback is None:
        return
    keep_going = callback(
        WorkspaceProgress(
            current_file=current_file,
            files_processed=files_processed,
            total_files=total_files,
            phase=phase,
        )
    )
    if keep_going is False:
        raise WorkspaceCancelledError(
            "Workspace operation cancelled by progress callback."
        )


@dataclass(frozen=True)
class WorkspaceEntry:
    """
    Immutable descriptor for a configuration, localization, or script file in a workspace or archive set.

    Attributes
    ----------
    key : str
        Normalized case-insensitive POSIX lookup key.
    path : str
        Display path (workspace-relative POSIX path on disk, or virtual entry path in archives).
    extension : str
        Normalized lowercase file extension (e.g. ``".ini"``, ``".inc"``, ``".str"``, ``".lua"``).
    disk_path : Path | None
        Canonical on-disk file path when backed by a filesystem directory, else ``None``.
    source_archive : Path | None
        Winning ``.big`` archive path when backed by ``BigArchive`` or ``BigOverlay``, else ``None``.
    override_count : int
        Number of earlier archives overridden by this entry in a ``BigOverlay`` (``0`` otherwise).
    """

    key: str
    path: str
    extension: str
    disk_path: Path | None = None
    source_archive: Path | None = None
    override_count: int = 0


def _normalize_virtual_key(path_str: str) -> str:
    """Normalize a virtual path to lowercase POSIX separators without leading slashes."""
    return _normalize_entry_path(path_str).lstrip("/")


def _matches_glob(path_str: str, pattern: str | None) -> bool:
    """Match a path case-insensitively against a glob pattern with slash normalization."""
    if not pattern or pattern == "*":
        return True
    return fnmatch.fnmatchcase(
        _normalize_virtual_key(path_str), _normalize_virtual_key(pattern)
    )


def _normalize_disk_key(path: Path) -> str:
    """Normalize a resolved filesystem path for case-insensitive dictionary lookups on Windows."""
    return os.path.normcase(str(path.resolve()))


def _discover_directory_archives(directory: Path) -> tuple[list[Path], list[Path]]:
    """Discover top-level `*.big` and `lang/*.big` archives in deterministic SAGE alphabetical order."""
    top_level: list[Path] = []
    for child in directory.iterdir():
        if child.is_file() and child.suffix.lower() == ".big":
            top_level.append(child.resolve())
    top_level.sort(key=lambda p: p.name.lower())

    lang_archives: list[Path] = []
    lang_dir = directory / "lang"
    if lang_dir.is_dir():
        for child in lang_dir.iterdir():
            if child.is_file() and child.suffix.lower() == ".big":
                lang_archives.append(child.resolve())
        lang_archives.sort(key=lambda p: p.name.lower())

    return top_level, lang_archives


def _resolve_virtual_candidate(
    base_dir: str,
    rel_path: str,
    virtual_root: str,
) -> tuple[str | None, bool]:
    """Resolve `rel_path` relative to `base_dir` and enforce containment inside `virtual_root`."""
    cleaned = rel_path.replace("\\", "/").strip()
    if not cleaned:
        return None, True
    if cleaned.startswith("/") or (len(cleaned) >= 2 and cleaned[1] == ":"):
        return None, False

    combined = f"{base_dir}/{cleaned}" if base_dir else cleaned
    stack: list[str] = []
    for part in combined.split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            if not stack:
                return None, False
            stack.pop()
        else:
            stack.append(part)

    normalized = "/".join(stack).lower()
    if (
        virtual_root
        and normalized != virtual_root
        and not normalized.startswith(f"{virtual_root}/")
    ):
        return None, False
    return normalized, True


class WorkspaceSource:
    """
    Read-only adapter over a disk workspace, ``BigArchive``, ``BigOverlay``, or sequence of ``.big`` files.

    Provides zero-copy parsing via Win32 memory mapping on disk and Buffer Protocol ingestion
    on ``.big`` payloads, plus unified virtual-root ``#include`` resolution using native
    ``lotm.ini.validate_include`` on disk and an equivalent virtual-chroot resolver on archives.

    Parameters
    ----------
    source : str | os.PathLike[str] | BigArchive | BigOverlay | Sequence[str | os.PathLike[str]]
        Directory path, single ``.big`` archive path, open ``BigArchive``, open ``BigOverlay``,
        or ordered sequence of ``.big`` archive paths.
    virtual_root : str | os.PathLike[str] | None, default=None
        Optional ``#include`` virtual root directory (on disk) or virtual prefix (in archives).
        Defaults to ``<source>/data/ini`` when present, otherwise the workspace or archive root.
    overrides : Mapping[str, bytes] | None, default=None
        Optional in-memory byte overrides keyed by virtual path (matched case-insensitively
        with slash normalization), taking precedence over disk and archive payloads.
    include_archives : bool, default=True
        When `source` is a directory containing top-level ``*.big`` or ``lang/*.big`` archives,
        automatically mount them in SAGE alphabetical order underneath loose disk files.

    Raises
    ------
    FileNotFoundError
        If a disk directory, ``.big`` file, or explicit disk ``virtual_root`` does not exist.
    ValueError
        If an empty sequence of archive paths is provided.
    BigArchiveError
        If a borrowed ``BigArchive`` or ``BigOverlay`` is already closed.

    Examples
    --------
    >>> with WorkspaceSource("mod_workspace") as ws:  # doctest: +SKIP
    ...     ini_files = ws.list_entries(extensions=(".ini", ".inc"))
    """

    def __init__(
        self,
        source: WorkspaceInput,
        *,
        virtual_root: str | os.PathLike[str] | None = None,
        overrides: Mapping[str, bytes] | None = None,
        include_archives: bool = True,
    ) -> None:
        self._stack = ExitStack()
        self._closed = False
        self._is_archive = False
        self._disk_root: Path | None = None
        self._disk_virtual_root: Path | None = None
        self._virtual_root_key: str = ""
        self._archive_handle: _big.BigArchive | _big.BigOverlay | None = None
        self._mounted_archives: tuple[Path, ...] = ()
        self._entries: list[WorkspaceEntry] = []
        self._entries_by_key: dict[str, WorkspaceEntry] = {}
        self._entries_by_disk_path: dict[str, WorkspaceEntry] = {}
        self._ui_entries: list[WorkspaceEntry] = []
        self._ui_entries_by_key: dict[str, WorkspaceEntry] = {}
        self._map_entries: list[WorkspaceEntry] = []
        self._map_entries_by_key: dict[str, WorkspaceEntry] = {}
        self._overrides: dict[str, bytes] = {}
        raw_overrides: dict[str, tuple[str, bytes]] = {}
        if overrides is not None:
            for raw_key, raw_bytes in overrides.items():
                norm_key = _normalize_virtual_key(raw_key)
                if not norm_key:
                    continue
                payload = bytes(raw_bytes)
                self._overrides[norm_key] = payload
                raw_overrides[norm_key] = (
                    raw_key.replace("\\", "/").lstrip("/"),
                    payload,
                )

        try:
            if isinstance(source, (_big.BigArchive, _big.BigOverlay)):
                if source.closed:
                    raise _big.BigArchiveError(
                        "Cannot open WorkspaceSource on a closed archive or overlay."
                    )
                self._is_archive = True
                self._archive_handle = source
                self._mounted_archives = (
                    tuple(source.mounted_archives)
                    if isinstance(source, _big.BigOverlay)
                    else (source.file_path,)
                )
                self._index_archive_entries(virtual_root)
            elif isinstance(source, (str, os.PathLike)):
                src_path = Path(source)
                if src_path.is_dir():
                    self._disk_root = src_path.resolve()
                    self._index_disk_entries(
                        virtual_root, include_archives=include_archives
                    )
                elif src_path.is_file():
                    self._is_archive = True
                    opened_arc = self._stack.enter_context(_big.BigArchive(src_path))
                    self._archive_handle = opened_arc
                    self._mounted_archives = (opened_arc.file_path,)
                    self._index_archive_entries(virtual_root)
                else:
                    raise FileNotFoundError(f"Workspace source not found: {src_path}")
            else:
                archive_paths = [Path(p) for p in source]
                if not archive_paths:
                    raise ValueError("Archive source sequence cannot be empty.")
                for arc_path in archive_paths:
                    if not arc_path.is_file():
                        raise FileNotFoundError(f"Archive not found: {arc_path}")
                self._is_archive = True
                opened_ov = self._stack.enter_context(
                    _big.BigOverlay.from_archives(archive_paths)
                )
                self._archive_handle = opened_ov
                self._mounted_archives = tuple(opened_ov.mounted_archives)
                self._index_archive_entries(virtual_root)

            if raw_overrides:
                added_override = False
                added_ui_override = False
                added_map_override = False
                for norm_key, (display_path, _) in raw_overrides.items():
                    ext = Path(display_path).suffix.lower()
                    if ext in WORKSPACE_EXTENSIONS:
                        if norm_key in self._entries_by_key:
                            continue
                        entry = WorkspaceEntry(
                            key=norm_key,
                            path=display_path,
                            extension=ext,
                        )
                        self._entries_by_key[norm_key] = entry
                        self._entries.append(entry)
                        added_override = True
                    elif ext in UI_EXTENSIONS:
                        if norm_key in self._ui_entries_by_key:
                            continue
                        ui_entry = WorkspaceEntry(
                            key=norm_key,
                            path=display_path,
                            extension=ext,
                        )
                        self._ui_entries_by_key[norm_key] = ui_entry
                        self._ui_entries.append(ui_entry)
                        added_ui_override = True
                    elif ext in MAP_EXTENSIONS:
                        if norm_key in self._map_entries_by_key:
                            continue
                        map_entry = WorkspaceEntry(
                            key=norm_key,
                            path=display_path,
                            extension=ext,
                        )
                        self._map_entries_by_key[norm_key] = map_entry
                        self._map_entries.append(map_entry)
                        added_map_override = True
                if added_override:
                    self._entries.sort(key=lambda e: e.key)
                    if (
                        virtual_root is None
                        and self._is_archive
                        and not self._virtual_root_key
                    ):
                        has_data_ini = any(
                            e.key.startswith("data/ini/")
                            for e in self._entries
                            if e.extension in INI_EXTENSIONS
                        )
                        if has_data_ini:
                            self._virtual_root_key = "data/ini"
                if added_ui_override:
                    self._ui_entries.sort(key=lambda e: e.key)
                if added_map_override:
                    self._map_entries.sort(key=lambda e: e.key)
        except BaseException:
            self.close()
            raise

    def _index_disk_entries(
        self,
        virtual_root: str | os.PathLike[str] | None,
        *,
        include_archives: bool = True,
    ) -> None:
        """Populate entry maps (with optional composite `.big` layering) for a filesystem directory."""
        assert self._disk_root is not None

        if include_archives:
            top_archives, lang_archives = _discover_directory_archives(self._disk_root)
            all_archives = [*top_archives, *lang_archives]
            if all_archives:
                opened_ov = self._stack.enter_context(
                    _big.BigOverlay.from_archives(all_archives)
                )
                self._archive_handle = opened_ov
                self._mounted_archives = tuple(opened_ov.mounted_archives)
                self._populate_entries_from_handle(opened_ov)

        if virtual_root is not None:
            vroot_path = Path(virtual_root)
            if not vroot_path.is_absolute():
                vroot_path = self._disk_root / vroot_path
            vroot_path = vroot_path.resolve()
            if not vroot_path.is_dir():
                raise FileNotFoundError(
                    f"Virtual root directory not found: {vroot_path}"
                )
            self._disk_virtual_root = vroot_path
        else:
            candidate = self._disk_root / "data" / "ini"
            self._disk_virtual_root = (
                candidate.resolve() if candidate.is_dir() else self._disk_root
            )

        try:
            rel_vroot = self._disk_virtual_root.relative_to(self._disk_root)
            self._virtual_root_key = (
                ""
                if rel_vroot == Path(".")
                else _normalize_virtual_key(rel_vroot.as_posix())
            )
        except ValueError:
            self._virtual_root_key = ""

        # Layer loose disk files on top of mounted archives as one highest-priority override layer.
        disk_root = self._disk_root
        all_exts = (*WORKSPACE_EXTENSIONS, *UI_EXTENSIONS, *MAP_EXTENSIONS)
        paths = sorted(
            (
                p
                for p in self._disk_root.rglob("*")
                if p.is_file() and p.suffix.lower() in all_exts
            ),
            key=lambda p: p.relative_to(disk_root).as_posix().lower(),
        )
        for path in paths:
            resolved = path.resolve()
            rel_posix = path.relative_to(self._disk_root).as_posix()
            norm_key = _normalize_virtual_key(rel_posix)
            ext = path.suffix.lower()

            if ext in WORKSPACE_EXTENSIONS:
                prev = self._entries_by_key.get(norm_key)
                override_count = (prev.override_count + 1) if prev is not None else 0
                entry = WorkspaceEntry(
                    key=norm_key,
                    path=rel_posix,
                    extension=ext,
                    disk_path=resolved,
                    override_count=override_count,
                )
                self._entries_by_key[norm_key] = entry
                self._entries_by_disk_path[_normalize_disk_key(resolved)] = entry
            elif ext in UI_EXTENSIONS:
                prev_ui = self._ui_entries_by_key.get(norm_key)
                override_count = (
                    (prev_ui.override_count + 1) if prev_ui is not None else 0
                )
                ui_entry = WorkspaceEntry(
                    key=norm_key,
                    path=rel_posix,
                    extension=ext,
                    disk_path=resolved,
                    override_count=override_count,
                )
                self._ui_entries_by_key[norm_key] = ui_entry
            else:
                prev_map = self._map_entries_by_key.get(norm_key)
                override_count = (
                    (prev_map.override_count + 1) if prev_map is not None else 0
                )
                map_entry = WorkspaceEntry(
                    key=norm_key,
                    path=rel_posix,
                    extension=ext,
                    disk_path=resolved,
                    override_count=override_count,
                )
                self._map_entries_by_key[norm_key] = map_entry

        self._entries = sorted(self._entries_by_key.values(), key=lambda e: e.key)
        self._ui_entries = sorted(self._ui_entries_by_key.values(), key=lambda e: e.key)
        self._map_entries = sorted(
            self._map_entries_by_key.values(), key=lambda e: e.key
        )

        if virtual_root is None and not self._virtual_root_key:
            has_data_ini = any(
                e.key.startswith("data/ini/")
                for e in self._entries
                if e.extension in INI_EXTENSIONS
            )
            if has_data_ini:
                self._virtual_root_key = "data/ini"

    def _populate_entries_from_handle(
        self, handle: _big.BigArchive | _big.BigOverlay
    ) -> None:
        """Index workspace and UI entries from an open `BigArchive` or `BigOverlay`."""
        if isinstance(handle, _big.BigOverlay):
            overlay_entries = sorted(
                handle.get_entries(),
                key=lambda e: _normalize_virtual_key(e.name),
            )
            for ov_entry in overlay_entries:
                ext = Path(ov_entry.name.replace("\\", "/")).suffix.lower()
                if ext in WORKSPACE_EXTENSIONS:
                    entry = WorkspaceEntry(
                        key=_normalize_virtual_key(ov_entry.name),
                        path=ov_entry.name,
                        extension=ext,
                        source_archive=ov_entry.source_archive,
                        override_count=int(ov_entry.override_count),
                    )
                    self._entries_by_key[entry.key] = entry
                elif ext in UI_EXTENSIONS:
                    ui_entry = WorkspaceEntry(
                        key=_normalize_virtual_key(ov_entry.name),
                        path=ov_entry.name,
                        extension=ext,
                        source_archive=ov_entry.source_archive,
                        override_count=int(ov_entry.override_count),
                    )
                    self._ui_entries_by_key[ui_entry.key] = ui_entry
                elif ext in MAP_EXTENSIONS:
                    map_entry = WorkspaceEntry(
                        key=_normalize_virtual_key(ov_entry.name),
                        path=ov_entry.name,
                        extension=ext,
                        source_archive=ov_entry.source_archive,
                        override_count=int(ov_entry.override_count),
                    )
                    self._map_entries_by_key[map_entry.key] = map_entry
        else:
            arc_file = handle.file_path
            raw_entries = sorted(
                handle.get_entries(),
                key=lambda e: _normalize_virtual_key(e.name),
            )
            for raw_entry in raw_entries:
                ext = Path(raw_entry.name.replace("\\", "/")).suffix.lower()
                if ext in WORKSPACE_EXTENSIONS:
                    entry = WorkspaceEntry(
                        key=_normalize_virtual_key(raw_entry.name),
                        path=raw_entry.name,
                        extension=ext,
                        source_archive=arc_file,
                    )
                    self._entries_by_key[entry.key] = entry
                elif ext in UI_EXTENSIONS:
                    ui_entry = WorkspaceEntry(
                        key=_normalize_virtual_key(raw_entry.name),
                        path=raw_entry.name,
                        extension=ext,
                        source_archive=arc_file,
                    )
                    self._ui_entries_by_key[ui_entry.key] = ui_entry
                elif ext in MAP_EXTENSIONS:
                    map_entry = WorkspaceEntry(
                        key=_normalize_virtual_key(raw_entry.name),
                        path=raw_entry.name,
                        extension=ext,
                        source_archive=arc_file,
                    )
                    self._map_entries_by_key[map_entry.key] = map_entry

    def _index_archive_entries(
        self, virtual_root: str | os.PathLike[str] | None
    ) -> None:
        """Populate entry maps and infer or normalize `virtual_root` for archive handles."""
        assert self._archive_handle is not None
        self._populate_entries_from_handle(self._archive_handle)
        self._entries = sorted(self._entries_by_key.values(), key=lambda e: e.key)
        self._ui_entries = sorted(self._ui_entries_by_key.values(), key=lambda e: e.key)
        self._map_entries = sorted(
            self._map_entries_by_key.values(), key=lambda e: e.key
        )

        if virtual_root is not None:
            raw_vroot = os.fspath(virtual_root).replace("\\", "/").strip("/")
            self._virtual_root_key = raw_vroot.lower()
        else:
            has_data_ini = any(
                e.key.startswith("data/ini/")
                for e in self._entries
                if e.extension in INI_EXTENSIONS
            )
            self._virtual_root_key = "data/ini" if has_data_ini else ""

    @property
    def closed(self) -> bool:
        """Return True if this workspace source has been closed."""
        return self._closed

    @property
    def is_archive(self) -> bool:
        """Return True if backed by a ``BigArchive`` or ``BigOverlay`` rather than disk."""
        return self._is_archive

    @property
    def virtual_root(self) -> Path | str:
        """Return the resolved ``#include`` virtual root (``Path`` on disk, ``str`` prefix in archives)."""
        if self._disk_virtual_root is not None:
            return self._disk_virtual_root
        return self._virtual_root_key

    @property
    def entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered ``.ini``, ``.inc``, ``.str``, and ``.lua`` entries in deterministic order."""
        return tuple(self._entries)

    @property
    def ui_entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered ``.apt`` and ``.const`` UI entries in deterministic sorted order."""
        return tuple(self._ui_entries)

    @property
    def map_entries(self) -> tuple[WorkspaceEntry, ...]:
        """Return all discovered ``.map`` entries in deterministic sorted order."""
        return tuple(self._map_entries)

    @property
    def mounted_archives(self) -> tuple[Path, ...]:
        """Return mounted ``.big`` archive paths in SAGE load order (empty for loose-only directories)."""
        return self._mounted_archives

    def close(self) -> None:
        """Close any owned archive handles and mark this source closed."""
        if not self._closed:
            self._closed = True
            self._stack.close()

    def __enter__(self) -> Self:
        """Enter the context manager and return ``self``."""
        if self._closed:
            raise _big.BigArchiveError(
                "Cannot enter context with a closed WorkspaceSource."
            )
        return self

    def __exit__(
        self, exc_type: object = None, exc_val: object = None, exc_tb: object = None
    ) -> None:
        """Exit the context manager and close owned resources."""
        self.close()

    def _ensure_open(self) -> None:
        """Verify that neither this wrapper nor a borrowed archive handle is closed."""
        if self._closed:
            raise _big.BigArchiveError("Cannot operate on a closed WorkspaceSource.")
        if self._archive_handle is not None and self._archive_handle.closed:
            raise _big.BigArchiveError("Underlying archive or overlay has been closed.")

    def list_entries(
        self,
        *,
        extensions: Sequence[str] = WORKSPACE_EXTENSIONS,
        filter_pattern: str = "*",
    ) -> list[WorkspaceEntry]:
        """
        Return discovered entries filtered by extension and case-insensitive glob pattern.

        Parameters
        ----------
        extensions : Sequence[str], default=WORKSPACE_EXTENSIONS
            Allowed lowercase file extensions (e.g. ``(".ini", ".inc")``).
        filter_pattern : str, default="*"
            Optional glob pattern matched against each entry path.

        Returns
        -------
        list[WorkspaceEntry]
            Matching workspace entries in deterministic sorted order.
        """
        self._ensure_open()
        ext_set = {ext.lower() for ext in extensions}
        return [
            entry
            for entry in self._entries
            if entry.extension in ext_set and _matches_glob(entry.path, filter_pattern)
        ]

    def list_ui_entries(
        self,
        *,
        extensions: Sequence[str] = UI_EXTENSIONS,
        filter_pattern: str = "*",
    ) -> list[WorkspaceEntry]:
        """
        Return discovered ``.apt`` and ``.const`` UI entries filtered by extension and glob pattern.

        Parameters
        ----------
        extensions : Sequence[str], default=UI_EXTENSIONS
            Allowed lowercase UI extensions (``".apt"``, ``".const"``).
        filter_pattern : str, default="*"
            Optional glob pattern matched against each entry path.

        Returns
        -------
        list[WorkspaceEntry]
            Matching UI entries in deterministic sorted order.
        """
        self._ensure_open()
        ext_set = {ext.lower() for ext in extensions}
        return [
            entry
            for entry in self._ui_entries
            if entry.extension in ext_set and _matches_glob(entry.path, filter_pattern)
        ]

    def list_map_entries(
        self,
        *,
        extensions: Sequence[str] = MAP_EXTENSIONS,
        filter_pattern: str = "*",
    ) -> list[WorkspaceEntry]:
        """
        Return discovered ``.map`` entries filtered by extension and glob pattern.

        Parameters
        ----------
        extensions : Sequence[str], default=MAP_EXTENSIONS
            Allowed lowercase map extensions (``(".map",)``).
        filter_pattern : str, default="*"
            Optional glob pattern matched against each entry path.

        Returns
        -------
        list[WorkspaceEntry]
            Matching map entries in deterministic sorted order.
        """
        self._ensure_open()
        ext_set = {ext.lower() for ext in extensions}
        return [
            entry
            for entry in self._map_entries
            if entry.extension in ext_set and _matches_glob(entry.path, filter_pattern)
        ]

    def resolve_entry_path(
        self, target: str | os.PathLike[str]
    ) -> WorkspaceEntry | None:
        """
        Resolve a user-supplied file path (relative, virtual-root-relative, or absolute) to an entry.

        Parameters
        ----------
        target : str | os.PathLike[str]
            Target path or archive entry name to locate.

        Returns
        -------
        WorkspaceEntry | None
            Matching ``WorkspaceEntry`` if present in this source, else ``None``.
        """
        raw = os.fspath(target)
        norm_key = _normalize_virtual_key(raw)
        if norm_key in self._entries_by_key:
            return self._entries_by_key[norm_key]

        if self._virtual_root_key:
            vroot_prefixed = f"{self._virtual_root_key}/{norm_key}"
            if vroot_prefixed in self._entries_by_key:
                return self._entries_by_key[vroot_prefixed]

        if self._disk_root is not None:
            candidate = Path(raw)
            probes: list[Path] = []
            if candidate.is_absolute():
                probes.append(candidate)
            else:
                probes.append(self._disk_root / candidate)
                if self._disk_virtual_root is not None:
                    probes.append(self._disk_virtual_root / candidate)
            for probe in probes:
                disk_key = _normalize_disk_key(probe)
                if disk_key in self._entries_by_disk_path:
                    return self._entries_by_disk_path[disk_key]

        return None

    def read_bytes(self, entry: WorkspaceEntry) -> bytes:
        """
        Read raw bytes for `entry` from live overrides, disk, or the underlying archive/overlay.

        Parameters
        ----------
        entry : WorkspaceEntry
            Entry descriptor belonging to this source.

        Returns
        -------
        bytes
            Raw file payload.
        """
        self._ensure_open()
        if entry.key in self._overrides:
            return self._overrides[entry.key]
        if entry.disk_path is not None:
            return entry.disk_path.read_bytes()
        assert self._archive_handle is not None
        return self._archive_handle.read_entry(entry.path)

    def extract_ui_str_keys(
        self,
        entry: WorkspaceEntry,
        *,
        categories: Collection[str] | None = None,
    ) -> list[AptStringReference]:
        """
        Extract ``CATEGORY:Identifier`` keys from a `.apt`/`.const` entry with bounded memory reads.

        Parameters
        ----------
        entry : WorkspaceEntry
            UI entry descriptor belonging to this source.
        categories : Collection[str] | None, default=None
            Optional case-insensitive allowlist of `.str` category prefixes.

        Returns
        -------
        list[AptStringReference]
            Extracted localization key references.
        """
        self._ensure_open()
        if entry.key in self._overrides:
            return extract_apt_str_keys(
                self._overrides[entry.key], categories=categories
            )
        if entry.disk_path is not None:
            return extract_apt_str_keys_from_file(
                entry.disk_path, categories=categories
            )
        assert self._archive_handle is not None
        raw = self._archive_handle.read_entry(
            entry.path, max_bytes=MAX_UI_FILE_SIZE + 1
        )
        return extract_apt_str_keys(raw, categories=categories)

    def extract_map_references(
        self,
        entry: WorkspaceEntry,
        *,
        include_terrain: bool = True,
        max_bytes: int | None = None,
    ) -> MapReferenceSet:
        """
        Extract cross-file references from a `.map` entry via the zero-copy fast-path scanner.

        Parameters
        ----------
        entry : WorkspaceEntry
            Map entry descriptor belonging to this source.
        include_terrain : bool, default=True
            Include `BlendTileData` `TextureClass` terrain texture references.
        max_bytes : int | None, default=None
            Optional upper bound on compressed input and uncompressed `CkMp` bytes.

        Returns
        -------
        MapReferenceSet
            Extracted asset references across objects, audio, upgrades, sciences,
            special powers, terrain textures, and localization keys.
        """
        self._ensure_open()
        limit = _validate_map_max_bytes(max_bytes)
        if entry.key in self._overrides:
            return _extract_map_references(
                self._overrides[entry.key],
                include_terrain=include_terrain,
                max_bytes=limit,
            )
        if entry.disk_path is not None:
            return _extract_map_references(
                entry.disk_path,
                include_terrain=include_terrain,
                max_bytes=limit,
            )
        assert self._archive_handle is not None
        read_limit = (MAX_MAP_UNCOMPRESSED_SIZE if limit is None else limit) + 1
        raw = self._archive_handle.read_entry(entry.path, max_bytes=read_limit)
        return _extract_map_references(
            raw, include_terrain=include_terrain, max_bytes=limit
        )

    def parse_ini(
        self, entry: WorkspaceEntry, *, strict: bool = False
    ) -> ConstructFile:
        """
        Parse an ``.ini`` or ``.inc`` entry zero-copy into a ``ConstructFile`` AST.

        Parameters
        ----------
        entry : WorkspaceEntry
            Entry descriptor to parse.
        strict : bool, default=False
            Whether to raise ``IniParseError`` on structural mismatches.

        Returns
        -------
        ConstructFile
            Parsed configuration AST.
        """
        self._ensure_open()
        if entry.key in self._overrides:
            return parse_ini(
                entry.path, strict=strict, file_content=self._overrides[entry.key]
            )
        if entry.disk_path is not None:
            return parse_ini(entry.disk_path, strict=strict)
        raw = self.read_bytes(entry)
        return parse_ini(entry.path, strict=strict, file_content=raw)

    def parse_str(self, entry: WorkspaceEntry, *, strict: bool = False) -> StrDocument:
        """
        Parse a ``.str`` entry zero-copy into a ``StrDocument`` AST.

        Parameters
        ----------
        entry : WorkspaceEntry
            Localization entry descriptor to parse.
        strict : bool, default=False
            Whether to raise ``StrParseError`` on structural mismatches.

        Returns
        -------
        StrDocument
            Parsed localization AST.
        """
        self._ensure_open()
        if entry.key in self._overrides:
            return parse_str(
                entry.path, strict=strict, file_content=self._overrides[entry.key]
            )
        if entry.disk_path is not None:
            return parse_str(entry.disk_path, strict=strict)
        raw = self.read_bytes(entry)
        return parse_str(entry.path, strict=strict, file_content=raw)

    def parse_lua(
        self,
        entry: WorkspaceEntry,
        *,
        strict: bool = False,
        allow_ini_comments: bool = False,
        dialect: LuaDialectInput = DEFAULT_LUA_VERSION,
    ) -> LuaDocument:
        """
        Parse a ``.lua`` entry zero-copy into a ``LuaDocument``.

        Parameters
        ----------
        entry : WorkspaceEntry
            Script entry descriptor to parse.
        strict : bool, default=False
            Whether to raise ``LuaParseError`` on lexical, structural, or dialect errors.
        allow_ini_comments : bool, default=False
            Whether to treat ``;`` and ``//`` outside strings as SAGE INI line comments.
        dialect : LuaDialect | str, default="4.0"
            Target Lua version profile.

        Returns
        -------
        LuaDocument
            Parsed Lua script document.
        """
        self._ensure_open()
        if entry.key in self._overrides:
            return parse_lua(
                entry.path,
                strict=strict,
                file_content=self._overrides[entry.key],
                allow_ini_comments=allow_ini_comments,
                dialect=dialect,
            )
        if entry.disk_path is not None:
            return parse_lua(
                entry.disk_path,
                strict=strict,
                allow_ini_comments=allow_ini_comments,
                dialect=dialect,
            )
        raw = self.read_bytes(entry)
        return parse_lua(
            entry.path,
            strict=strict,
            file_content=raw,
            allow_ini_comments=allow_ini_comments,
            dialect=dialect,
        )

    def resolve_include(
        self,
        node: IncludeNode,
        current_entry: WorkspaceEntry,
    ) -> tuple[WorkspaceEntry | None, IncludeStatus, str | None]:
        """
        Resolve an ``IncludeNode`` relative to `current_entry` strictly inside ``virtual_root``.

        On disk, delegates directly to ``lotm.ini.validate_include``. On archive sources,
        enforces equivalent two-stage virtual chroot confinement (current entry directory
        first, then ``virtual_root``).

        Parameters
        ----------
        node : IncludeNode
            Parsed ``#include`` AST node.
        current_entry : WorkspaceEntry
            Workspace entry containing `node`.

        Returns
        -------
        tuple[WorkspaceEntry | None, IncludeStatus, str | None]
            ``(resolved_entry, status, error_message)`` where ``status`` is ``"resolved"``,
            ``"missing"``, or ``"security_violation"``.
        """
        self._ensure_open()
        if current_entry.disk_path is not None and self._disk_virtual_root is not None:
            try:
                resolved_path = validate_include(
                    node, current_entry.disk_path, self._disk_virtual_root
                )
            except IniSecurityError as exc:
                return None, "security_violation", str(exc)
            except IniParseError as exc:
                # Fall back to virtual entry map (e.g. in-memory overrides or composite archives)
                virt_entry, virt_status, _ = self._resolve_virtual_include(
                    node, current_entry
                )
                if virt_status == "resolved":
                    return virt_entry, "resolved", None
                return None, "missing", str(exc)

            disk_key = _normalize_disk_key(resolved_path)
            existing = self._entries_by_disk_path.get(disk_key)
            if existing is not None:
                return existing, "resolved", None

            assert self._disk_root is not None
            try:
                rel_display = resolved_path.relative_to(self._disk_root).as_posix()
            except ValueError:
                rel_display = resolved_path.as_posix()
            external_entry = WorkspaceEntry(
                key=_normalize_virtual_key(rel_display),
                path=rel_display,
                extension=resolved_path.suffix.lower(),
                disk_path=resolved_path,
            )
            return external_entry, "resolved", None

        return self._resolve_virtual_include(node, current_entry)

    def _resolve_virtual_include(
        self,
        node: IncludeNode,
        current_entry: WorkspaceEntry,
    ) -> tuple[WorkspaceEntry | None, IncludeStatus, str | None]:
        """Resolve an `IncludeNode` against `self._entries_by_key` under virtual-root chroot."""
        clean = node.clean_path
        if not clean:
            return None, "missing", f"Include file not found: {node.raw_path}"

        slash_idx = current_entry.key.rfind("/")
        current_dir = current_entry.key[:slash_idx] if slash_idx != -1 else ""

        local_key, local_in_root = _resolve_virtual_candidate(
            current_dir, clean, self._virtual_root_key
        )
        if (
            local_in_root
            and local_key is not None
            and local_key in self._entries_by_key
        ):
            return self._entries_by_key[local_key], "resolved", None

        root_key, root_in_root = _resolve_virtual_candidate(
            self._virtual_root_key, clean, self._virtual_root_key
        )
        if root_in_root and root_key is not None and root_key in self._entries_by_key:
            return self._entries_by_key[root_key], "resolved", None

        if not local_in_root and not root_in_root:
            vroot_label = self._virtual_root_key or "<archive_root>"
            return (
                None,
                "security_violation",
                f"Security violation: {node.raw_path} escapes virtual root {vroot_label}",
            )

        return None, "missing", f"Include file not found: {node.raw_path}"
