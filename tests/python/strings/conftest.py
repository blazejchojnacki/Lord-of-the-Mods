"""
@file tests/python/strings/conftest.py
@brief Shared Pytest fixtures for SAGE .str localization test suites.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture
def sample_str_content() -> str:
    """Return a valid SAGE .str localization payload with comments and custom categories."""
    return (
        "; Localization file comment\n"
        "\n"
        "; Hero display name\n"
        "OBJECT:GondorAragorn ; inline hdr\n"
        '    "Aragorn, Son of Arathorn" ; text cmt\n'
        "End ; end cmt\n"
        "\n"
        "GUI:StartButton\n"
        '    "Start Game"\n'
        "END\n"
        "\n"
        "CUSTOM_MOD:BannerTitle\n"
        '    "Banner of Gondor"\n'
        "End\n"
    )


@pytest.fixture
def sample_str_file(tmp_path: Path, sample_str_content: str) -> Path:
    """Create a temporary valid .str localization file on disk."""
    str_path = tmp_path / "lotr.str"
    str_path.write_text(sample_str_content, encoding="utf-8")
    return str_path


@pytest.fixture
def malformed_str_file(tmp_path: Path) -> Path:
    """Create a temporary .str file containing orphan, stray End, and unclosed errors."""
    bad_path = tmp_path / "malformed.str"
    bad_path.write_text(
        'OrphanLine = 1\nEnd\nOBJECT:UnclosedEntry\n    "Missing End"\n',
        encoding="utf-8",
    )
    return bad_path


@pytest.fixture
def str_mod_directory(tmp_path: Path, sample_str_content: str) -> Path:
    """Create a directory tree containing top-level and nested .str files plus non-.str noise."""
    root = tmp_path / "lang_workspace"
    nested = root / "sub"
    nested.mkdir(parents=True)

    (root / "lotr.str").write_text(sample_str_content, encoding="utf-8")
    (nested / "extra.str").write_text(
        'TOOLTIP:SwordTip\n    "Forged blade"\nEnd\n\n',
        encoding="utf-8",
    )
    (root / "notes.txt").write_text("Ignored plain text", encoding="utf-8")
    return root
