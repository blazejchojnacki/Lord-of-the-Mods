"""
@file tests/python/pipeline/conftest.py
@brief Shared Pytest fixtures for lotm.pipeline archive-to-AST test suites.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from lotm import big, ini


@pytest.fixture
def sample_archive(tmp_path: Path) -> Path:
    """Create a sample BIG4 archive with .ini, .inc, .str, and binary .dds entries."""
    archive_path = tmp_path / "base.big"
    payloads = {
        "data/ini/weapon.ini": (
            b"Weapon   GondorSword // header\n    Damage=50 // slash\nEND\n"
        ),
        "data/ini/includes/armor.inc": (
            b"ArmorSet\n    Conditions = NONE\n    Armor = DEFAULT 25%\nEnd\n"
        ),
        "lang/lotr.str": (b'OBJECT:GondorSword // hdr\n    "Gondor Sword"\nend\n'),
        "art/textures/sword.dds": b"DDS_RAW_BINARY_PAYLOAD",
    }
    archive_path.write_bytes(big.pack_to_memory(payloads))
    return archive_path


@pytest.fixture
def make_gondor_sword_mutator() -> Callable[
    [str, str], Callable[[ini.ConstructFile], None]
]:
    """Return a factory building AST mutators for the sample `Weapon GondorSword` block."""

    def _factory(key: str, value: str) -> Callable[[ini.ConstructFile], None]:
        def _mutate(doc: ini.ConstructFile) -> None:
            wpn = doc.find_block("Weapon", "GondorSword")
            assert wpn is not None
            wpn.set_value(key, value)

        return _mutate

    return _factory


@pytest.fixture
def open_temp_archive(tmp_path: Path) -> Callable[[str, bytes], big.BigArchive]:
    """Return a helper that writes BIG4 bytes under `tmp_path` and returns an open BigArchive."""

    def _open(filename: str, data: bytes) -> big.BigArchive:
        path = tmp_path / filename
        path.write_bytes(data)
        return big.BigArchive(path)

    return _open
