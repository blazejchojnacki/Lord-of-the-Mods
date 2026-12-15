"""
@file examples/demo_lua_workflow.py
@brief End-to-end demonstration of lotm.lua formatting, linting, refactoring, and workspace cross-referencing.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from lotm import ini, lua, workspace


def setup_sample_mod(root: Path) -> tuple[Path, Path]:
    """
    Create a tiny temporary mod workspace containing a SAGE INI file with `BeginScript`
    and a standalone `.lua` helper script.

    Parameters
    ----------
    root : Path
        Root directory for the temporary demo workspace.

    Returns
    -------
    tuple[Path, Path]
        `(ini_path, lua_path)` written under `root`.

    Examples
    --------
    >>> ini_p, lua_p = setup_sample_mod(Path("demo_lua_workspace"))  # doctest: +SKIP
    """
    ini_path = root / "data" / "ini" / "object" / "gondor_soldier.ini"
    lua_path = root / "data" / "scripts" / "unit_helpers.lua"
    ini_path.parent.mkdir(parents=True, exist_ok=True)
    lua_path.parent.mkdir(parents=True, exist_ok=True)

    ini_path.write_text(
        "Upgrade Upgrade_GondorForgedBlades\n"
        "    Type = OBJECT\n"
        "End\n"
        "AudioEvent GondorBladeDraw\n"
        "End\n"
        "Object GondorSoldier\n"
        "    Draw = W3DHordeModelDraw ModuleTag_01\n"
        "        AnimationState = IDLE\n"
        "            StateName = STATE_Idle\n"
        "        End\n"
        "        TransitionState = TRANS_IdleToReady\n"
        "        End\n"
        "        AnimationState = SELECTED\n"
        "            BeginScript\n"
        "                Prev=CurDrawablePrevAnimationState()\n"
        '                if Prev=="STATE_Idle" then CurDrawableSetTransitionAnimState("TRANS_IdleToReady") end\n'
        '                CurDrawableShowSubObject("OLD_SWORD")\n'
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )

    lua_path.write_text(
        "function GrantModUpgrades(self)\n"
        '    ObjectGrantUpgrade(self, "Upgrade_GondorForgedBlades")\n'
        '    CurDrawablePlaySound("GondorBladeDraw")\n'
        '    CurDrawablePlaySound("MissingAudioEvent")\n'
        "end\n",
        encoding="utf-8",
    )
    return ini_path, lua_path


def main() -> int:
    """
    Demonstrate Lua 4.0 dialect inspection, refactoring, INI script formatting, and
    cross-file workspace diagnostics.

    Returns
    -------
    int
        Process exit code (`0` on success).

    Examples
    --------
    >>> rc = main()  # doctest: +SKIP
    """
    demo_root = Path(__file__).parent.resolve() / "demo_lua_workspace"
    print("--- lotm.lua End-to-End Demo ---")

    try:
        ini_path, lua_path = setup_sample_mod(demo_root)

        # Format the INI file including its embedded BeginScript Lua body
        formatted_ini = ini.format_ini(
            ini_path,
            options=ini.IniFormatOptions.canonical(),
        )
        print("Canonical INI + BeginScript output:")
        print(formatted_ini)

        # Refactor a W3D sub-object argument inside a Lua snippet
        refactored_lua = lua.rename_string_argument(
            'CurDrawableShowSubObject("OLD_SWORD")\n',
            "CurDrawableShowSubObject",
            "OLD_SWORD",
            "FORGED_BLADE",
        )
        print(f"Refactored Lua call: {refactored_lua.strip()}")

        # Inspect standalone script and run cross-file workspace diagnostics
        report = lua.inspect_lua(lua_path)
        print(
            f"Inspected {report.file_path.name}: dialect={report.dialect}, "
            f"functions={report.functions}, sage_calls={report.sage_api_calls}"
        )

        ws_idx = workspace.index_workspace(demo_root)
        print(
            f"Indexed sub-object references: "
            f"{[(r.subobject_name, r.action) for r in ws_idx.subobject_references]}"
        )
        ws_report = workspace.analyze_workspace(ws_idx)
        for missing in ws_report.missing_script_references:
            print(
                f"Missing {missing.expected_kind} '{missing.target_name}' "
                f"in {missing.source_entry.path}:{missing.line} ({missing.callee})"
            )
        return 0
    finally:
        shutil.rmtree(demo_root, ignore_errors=True)
        print("Cleaned up Lua demo workspace.")


if __name__ == "__main__":
    sys.exit(main())
