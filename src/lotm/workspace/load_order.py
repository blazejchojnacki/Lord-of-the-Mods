"""
@file src/lotm/workspace/load_order.py
@brief SAGE engine game launch command parser and deterministic archive/loose load-order resolver.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, TypeAlias

from lotm._core import big as _big

from .sources import (
    _discover_directory_archives,
    _normalize_disk_key,
    _normalize_virtual_key,
)

# Windows specific. Change for POSIX
_SHELL32 = ctypes.WinDLL("shell32", use_last_error=True)
_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
_SHELL32.CommandLineToArgvW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.POINTER(ctypes.c_int),
]
_SHELL32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
_KERNEL32.LocalFree.argtypes = [ctypes.c_void_p]
_KERNEL32.LocalFree.restype = ctypes.c_void_p

LoadLayerKind: TypeAlias = Literal[
    "base_archive",
    "lang_archive",
    "mod_archive",
    "mod_directory",
    "loose_directory",
]


@dataclass(frozen=True)
class LoadLayer:
    """
    A single archive or loose-file directory layer in a SAGE game launch load order.

    Attributes
    ----------
    kind : Literal["base_archive", "lang_archive", "mod_archive", "mod_directory", "loose_directory"]
        Origin category of the layer within the SAGE virtual filesystem.
    path : Path
        Resolved filesystem path to the ``.big`` archive or loose directory.
    priority : int
        0-based load priority (higher values override lower values).
    entry_count : int
        Number of virtual file entries contributed by this layer.
    """

    kind: LoadLayerKind
    path: Path
    priority: int
    entry_count: int


@dataclass(frozen=True)
class ResolvedFileEntry:
    """
    Effective virtual file winner and override chain resolved across a game launch load order.

    Attributes
    ----------
    key : str
        Normalized case-insensitive POSIX virtual path key.
    path : str
        Display path as provided by the winning layer.
    winning_layer : LoadLayer
        Highest-priority layer supplying the effective file payload.
    layers : tuple[LoadLayer, ...]
        All layers containing this virtual path, ordered from lowest to highest priority.
    override_count : int
        Number of earlier layers shadowed by ``winning_layer`` (``len(layers) - 1``).
    """

    key: str
    path: str
    winning_layer: LoadLayer
    layers: tuple[LoadLayer, ...]
    override_count: int


@dataclass(frozen=True)
class GameLoadOrder:
    """
    Deterministic SAGE virtual filesystem load order resolved from a game launch command.

    Attributes
    ----------
    executable : Path | None
        Parsed game executable path from the launch command, if present.
    base_game_dir : Path
        Resolved base game installation directory.
    mod_targets : tuple[Path, ...]
        Resolved ``-mod`` archive or directory targets in command-line order.
    layers : tuple[LoadLayer, ...]
        Ordered load layers from lowest priority (base ``.big``) to highest priority (loose files).
    entries : Mapping[str, ResolvedFileEntry]
        Read-only mapping from normalized virtual path keys to their effective ``ResolvedFileEntry``.
    """

    executable: Path | None
    base_game_dir: Path
    mod_targets: tuple[Path, ...]
    layers: tuple[LoadLayer, ...]
    entries: Mapping[str, ResolvedFileEntry]

    def resolve(self, virtual_path: str) -> ResolvedFileEntry | None:
        """
        Resolve the winning layer and override metadata for ``virtual_path``.

        Parameters
        ----------
        virtual_path : str
            Case-insensitive virtual path inside the SAGE filesystem.

        Returns
        -------
        ResolvedFileEntry | None
            Winning file record if present across any mounted layer, else ``None``.
        """
        return self.entries.get(_normalize_virtual_key(virtual_path))

    def get_override_chain(self, virtual_path: str) -> tuple[LoadLayer, ...]:
        """
        Return the ordered override chain for ``virtual_path`` (lowest priority first).

        Parameters
        ----------
        virtual_path : str
            Case-insensitive virtual path inside the SAGE filesystem.

        Returns
        -------
        tuple[LoadLayer, ...]
            Layers containing ``virtual_path`` from base to winner, or an empty tuple if absent.
        """
        resolved = self.resolve(virtual_path)
        return () if resolved is None else resolved.layers

    def shadowed_entries(self) -> tuple[ResolvedFileEntry, ...]:
        """
        Return all virtual entries overridden by at least one higher-priority layer.

        Returns
        -------
        tuple[ResolvedFileEntry, ...]
            Resolved entries with ``override_count > 0`` in sorted key order.
        """
        return tuple(
            entry for entry in self.entries.values() if entry.override_count > 0
        )


def _split_windows_command_line(command: str) -> list[str]:
    """Split a Windows launch command line using isolated Win32 `CommandLineToArgvW` bindings."""
    stripped = command.strip()
    if not stripped:
        return []

    argc = ctypes.c_int(0)
    argv_ptr = _SHELL32.CommandLineToArgvW(stripped, ctypes.byref(argc))
    if not argv_ptr:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return [argv_ptr[i] for i in range(argc.value) if argv_ptr[i] is not None]
    finally:
        _KERNEL32.LocalFree(argv_ptr)


def _scan_loose_directory_entries(
    directory: Path,
    *,
    excluded_dirs: Sequence[Path] = (),
) -> list[tuple[str, str]]:
    """Collect sorted `(normalized_key, display_posix)` pairs for loose non-`.big` files in `directory`."""
    excluded_keys = {_normalize_disk_key(ex) for ex in excluded_dirs}
    if _normalize_disk_key(directory) in excluded_keys:
        return []
    entries: list[tuple[str, str]] = []
    for root_str, dirnames, filenames in os.walk(directory):
        root_path = Path(root_str)
        if excluded_keys:
            dirnames[:] = [
                d
                for d in dirnames
                if _normalize_disk_key(root_path / d) not in excluded_keys
            ]
        for filename in filenames:
            candidate = root_path / filename
            if candidate.suffix.lower() == ".big":
                continue
            rel_posix = candidate.relative_to(directory).as_posix()
            norm_key = _normalize_virtual_key(rel_posix)
            if norm_key:
                entries.append((norm_key, rel_posix))
    entries.sort(key=lambda item: item[0])
    return entries


def _scan_archive_entries(archive_path: Path) -> list[tuple[str, str]]:
    """Collect sorted, case-deduplicated `(normalized_key, display_name)` pairs from a `.big` header."""
    deduped: dict[str, str] = {}
    with _big.BigArchive(archive_path) as arc:
        for entry in arc.get_entries():
            norm_key = _normalize_virtual_key(entry.name)
            if norm_key:
                deduped[norm_key] = entry.name
    return sorted(deduped.items(), key=lambda item: item[0])


def resolve_game_load_order(
    command: str | Sequence[str],
    *,
    base_game_dir: str | os.PathLike[str] | None = None,
) -> GameLoadOrder:
    """
    Parse a SAGE game launch command and resolve deterministic archive, ``-mod``, and loose-file layers.

    Evaluates layers in SAGE virtual filesystem override order (lowest priority first):
    1. Base directory top-level ``*.big`` archives (case-insensitive alphabetical order).
    2. Base directory ``lang/*.big`` archives (case-insensitive alphabetical order).
    3. Each ``-mod`` target in command-line order (single ``.big`` archive, or a mod directory's
       ``*.big`` + ``lang/*.big`` + loose files).
    4. Loose files in ``base_game_dir`` counted as one highest-priority override layer.

    Parameters
    ----------
    command : str | Sequence[str]
        Windows launch command string (parsed via ``CommandLineToArgvW``) or pre-split argv sequence.
    base_game_dir : str | os.PathLike[str] | None, default=None
        Optional explicit base game installation directory. When ``None``, inferred from the
        executable path in ``command``.

    Returns
    -------
    GameLoadOrder
        Ordered ``LoadLayer`` records plus effective per-virtual-path winners and override chains.

    Raises
    ------
    ValueError
        If ``base_game_dir`` cannot be inferred from ``command`` or a ``-mod`` flag has an empty or missing value.
    FileNotFoundError
        If ``base_game_dir`` or a ``-mod`` target does not exist.
    """
    argv = (
        _split_windows_command_line(command)
        if isinstance(command, str)
        else [str(tok) for tok in command]
    )

    executable: Path | None = None
    arg_start = 0
    if argv and not argv[0].startswith(("-", "/")):
        executable = Path(argv[0])
        arg_start = 1

    if base_game_dir is not None:
        resolved_base = Path(base_game_dir).resolve()
    elif executable is not None:
        resolved_base = executable.resolve().parent
    else:
        raise ValueError(
            "Cannot infer base_game_dir from command; pass base_game_dir explicitly."
        )

    if not resolved_base.is_dir():
        raise FileNotFoundError(f"Base game directory not found: {resolved_base}")

    mod_targets: list[Path] = []
    idx = arg_start
    while idx < len(argv):
        token = argv[idx]
        if token.lower() in ("-mod", "/mod"):
            if idx + 1 >= len(argv):
                raise ValueError(f"Flag '{token}' requires a target path argument.")
            raw_mod = argv[idx + 1]
            if not raw_mod.strip():
                raise ValueError(
                    f"Flag '{token}' requires a non-empty target path argument."
                )
            mod_path = Path(raw_mod)
            if not mod_path.is_absolute():
                mod_path = resolved_base / mod_path
            resolved_mod = mod_path.resolve()
            if not resolved_mod.exists():
                raise FileNotFoundError(f"Mod target not found: {resolved_mod}")
            mod_targets.append(resolved_mod)
            idx += 2
            continue
        idx += 1

    layers: list[LoadLayer] = []
    entry_layers: dict[str, list[LoadLayer]] = {}
    entry_display: dict[str, str] = {}

    def _mount_layer(
        kind: LoadLayerKind,
        path: Path,
        items: list[tuple[str, str]],
    ) -> None:
        layer = LoadLayer(
            kind=kind,
            path=path,
            priority=len(layers),
            entry_count=len(items),
        )
        layers.append(layer)
        for key, display in items:
            entry_layers.setdefault(key, []).append(layer)
            entry_display[key] = display

    base_archives, lang_archives = _discover_directory_archives(resolved_base)
    for arc_path in base_archives:
        _mount_layer("base_archive", arc_path, _scan_archive_entries(arc_path))
    for arc_path in lang_archives:
        _mount_layer("lang_archive", arc_path, _scan_archive_entries(arc_path))

    nested_mod_dirs: list[Path] = []
    for mod_target in mod_targets:
        if mod_target.is_file():
            _mount_layer("mod_archive", mod_target, _scan_archive_entries(mod_target))
        elif mod_target.is_dir():
            nested_mod_dirs.append(mod_target)
            mod_top, mod_lang = _discover_directory_archives(mod_target)
            for arc_path in (*mod_top, *mod_lang):
                _mount_layer("mod_archive", arc_path, _scan_archive_entries(arc_path))
            mod_loose = _scan_loose_directory_entries(mod_target)
            if mod_loose:
                _mount_layer("mod_directory", mod_target, mod_loose)

    base_loose = _scan_loose_directory_entries(
        resolved_base, excluded_dirs=nested_mod_dirs
    )
    if base_loose:
        _mount_layer("loose_directory", resolved_base, base_loose)

    resolved_entries: dict[str, ResolvedFileEntry] = {}
    for key in sorted(entry_layers.keys()):
        chain = tuple(entry_layers[key])
        resolved_entries[key] = ResolvedFileEntry(
            key=key,
            path=entry_display[key],
            winning_layer=chain[-1],
            layers=chain,
            override_count=len(chain) - 1,
        )

    return GameLoadOrder(
        executable=executable,
        base_game_dir=resolved_base,
        mod_targets=tuple(mod_targets),
        layers=tuple(layers),
        entries=MappingProxyType(resolved_entries),
    )
