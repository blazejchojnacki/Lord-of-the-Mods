"""
@file tests/python/big/test_big_import.py
@brief Sanity checks for package imports and public symbol exports.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import importlib


def test_native_core_import() -> None:
    """Verify that the private native C++ extension core loads cleanly."""
    core = importlib.import_module("lotm._core")
    assert hasattr(core, "big"), "Native extension missing 'big' submodule"


def test_big_subpackage_exports() -> None:
    """Verify that lotm.big exposes the unified C++ and Python public interface."""
    from lotm import big

    # Native classes
    assert hasattr(big, "BigArchive")
    assert hasattr(big, "BigPacker")
    assert hasattr(big, "BigEntry")
    assert hasattr(big, "BigOverwriteEntry")
    assert hasattr(big, "ProgressReport")
    assert hasattr(big, "BigDiff")
    assert hasattr(big, "BigDiffModifiedEntry")
    assert hasattr(big, "BigDiffResult")
    assert hasattr(big, "BigOverlay")
    assert hasattr(big, "BigOverlayEntry")

    # Native exception hierarchy
    assert hasattr(big, "BigArchiveError")
    assert hasattr(big, "BigFormatError")
    assert hasattr(big, "BigSecurityError")
    assert hasattr(big, "BigEntryNotFoundError")
    assert hasattr(big, "BigCancelledError")
    assert issubclass(big.BigArchiveError, RuntimeError)
    assert issubclass(big.BigFormatError, big.BigArchiveError)
    assert issubclass(big.BigSecurityError, big.BigArchiveError)
    assert issubclass(big.BigEntryNotFoundError, big.BigArchiveError)
    assert issubclass(big.BigEntryNotFoundError, KeyError)
    assert issubclass(big.BigCancelledError, big.BigArchiveError)

    # Pure Python API helpers
    assert hasattr(big, "create_patch")
    assert hasattr(big, "create_patch_to_memory")
    assert hasattr(big, "diff")
    assert hasattr(big, "find_overwrites")
    assert hasattr(big, "load_overlay")
    assert hasattr(big, "pack")
    assert hasattr(big, "pack_to_memory")
    assert hasattr(big, "unpack")
    assert callable(big.create_patch)
    assert callable(big.create_patch_to_memory)
    assert callable(big.diff)
    assert callable(big.find_overwrites)
    assert callable(big.load_overlay)
    assert callable(big.pack)
    assert callable(big.pack_to_memory)
    assert callable(big.unpack)


def test_cli_modules_import() -> None:
    """Verify that CLI entry point handlers and __main__ module are discoverable."""
    from lotm.big import cli

    main_mod = importlib.import_module("lotm.big.__main__")
    assert hasattr(main_mod, "cli_entry")
    assert hasattr(cli, "build_parser")
    assert hasattr(cli, "register_subparser")
    assert hasattr(cli, "main")
    assert hasattr(cli, "cli_entry")
    assert callable(cli.build_parser)
    assert callable(cli.register_subparser)
    assert callable(cli.main)
    assert callable(cli.cli_entry)
