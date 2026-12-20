"""
@file src/lotm/big/__main__.py
@brief Module execution entry point for python -m lotm.big

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from lotm.big.cli import cli_entry

if __name__ == "__main__":  # pragma: no cover
    cli_entry()
