"""
@file tests/python/workspace/test_lua_workspace.py
@brief Comprehensive Track 4 tests for Lua discovery, indexing, cross-referencing, tracing, and diagnostics in lotm.workspace.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lotm import big, lua, workspace
from lotm.workspace import diagnostics as diagnostics_mod


def test_workspace_source_lua_discovery_overlay_and_preprocessor_scoping(
    tmp_path: Path,
) -> None:
    """Verify WorkspaceSource discovers/parses .lua across disk, archive, and overlay while PreprocessorIndex excludes .lua."""
    disk_root = tmp_path / "disk_ws"
    (disk_root / "data" / "ini").mkdir(parents=True)
    (disk_root / "data" / "scripts").mkdir(parents=True)
    (disk_root / "data" / "ini" / "unit.ini").write_text(
        "Object DiskHero\nEnd\n", encoding="utf-8"
    )
    (disk_root / "data" / "scripts" / "events.lua").write_text(
        'function OnDiskEvent(self)\n    CurDrawableShowSubObject("BLADE")\nend\n',
        encoding="utf-8",
    )

    with workspace.WorkspaceSource(disk_root) as ws:
        lua_entries = ws.list_entries(extensions=(".lua",))
        assert [e.path for e in lua_entries] == ["data/scripts/events.lua"]
        doc = ws.parse_lua(lua_entries[0], strict=True)
        assert [fn.name for fn in doc.functions] == ["OnDiskEvent"]

    # PreprocessorIndex stays strictly scoped to .ini and .inc
    prep = workspace.index_preprocessor(disk_root)
    assert list(prep.documents.keys()) == ["data/ini/unit.ini"]
    assert "data/scripts/events.lua" not in prep.documents

    # BigArchive and BigOverlay .lua discovery, parsing, and shadowing
    base_big = tmp_path / "01_base.big"
    mod_big = tmp_path / "02_mod.big"
    base_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/unit.ini": b"Object ArcHero\nEnd\n",
                "data/scripts/scripts.lua": b"function BaseFn()\n    return 1\nend\n",
            }
        )
    )
    mod_big.write_bytes(
        big.pack_to_memory(
            {
                "data/scripts/scripts.lua": b"function ModFn()\n    return 2\nend\n",
            }
        )
    )

    with workspace.WorkspaceSource(base_big) as arc_ws:
        arc_lua = arc_ws.resolve_entry_path("data/scripts/scripts.lua")
        assert arc_lua is not None
        arc_doc = arc_ws.parse_lua(arc_lua, strict=True)
        assert [fn.name for fn in arc_doc.functions] == ["BaseFn"]

    with (
        big.load_overlay([base_big, mod_big]) as overlay,
        workspace.WorkspaceSource(overlay) as ov_ws,
    ):
        ov_lua = ov_ws.resolve_entry_path("data/scripts/scripts.lua")
        assert ov_lua is not None
        assert ov_lua.source_archive == mod_big
        assert ov_lua.override_count == 1
        ov_doc = ov_ws.parse_lua(ov_lua, strict=True)
        assert [fn.name for fn in ov_doc.functions] == ["ModFn"]


def test_workspace_index_lua_calls_subobjects_dialect_and_errors(
    tmp_path: Path,
) -> None:
    """Verify WorkspaceIndex standalone/embedded Lua extraction, SubObject hooks, dialect, and error modes."""
    ws_root = tmp_path / "lua_idx_ws"
    (ws_root / "data" / "ini").mkdir(parents=True)
    (ws_root / "data" / "scripts").mkdir(parents=True)

    (ws_root / "data" / "ini" / "hero.ini").write_text(
        "Object GondorHero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = EMPTY_STATE\n"
        "            BeginScript\n"
        "            EndScript\n"
        "        End\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        '                CurDrawableShowSubObject("MESH_SHOW_1")\n'
        '                CurDrawableHideSubObject("MESH_HIDE_1")\n'
        '                CurDrawableShowSubObjectPermanently("MESH_SHOW_PERM")\n'
        '                CurDrawableHideSubObjectPermanently("MESH_HIDE_PERM")\n'
        "                CurDrawableShowSubObject(dynamicSubObj)\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    (ws_root / "data" / "scripts" / "hooks.lua").write_text(
        "function OnHeroSpawn(self)\n"
        '    ObjectShowSubObjectPermanently(self, "MESH_OBJ_SHOW", true)\n'
        '    ObjectHideSubObjectPermanently(self, "MESH_OBJ_HIDE", true)\n'
        '    CustomGlobalCall("arg0")\n'
        "end\n",
        encoding="utf-8",
    )

    idx = workspace.index_workspace(ws_root, lua_dialect="bfme2")
    assert idx.lua_dialect == lua.LuaDialect.Lua40
    assert idx.parse_errors == ()
    assert list(idx.lua_documents.keys()) == ["data/scripts/hooks.lua"]

    # ScriptCallSite extraction from both embedded BeginScript and standalone .lua
    embedded_calls = [c for c in idx.script_calls if c.is_embedded]
    standalone_calls = [c for c in idx.script_calls if not c.is_embedded]
    assert len(embedded_calls) == 5
    assert all(c.enclosing_construct == "Object GondorHero" for c in embedded_calls)
    assert all(len(c.block_path) == 3 for c in embedded_calls)
    assert len(standalone_calls) == 3
    assert all(c.enclosing_construct is None for c in standalone_calls)
    assert all(c.block_path == () for c in standalone_calls)

    # All 6 SubObject hooks extracted with show/hide action; non-string arg skipped
    subobjects = {
        (s.subobject_name, s.callee, s.action, s.enclosing_construct)
        for s in idx.subobject_references
    }
    assert subobjects == {
        ("MESH_SHOW_1", "CurDrawableShowSubObject", "show", "Object GondorHero"),
        ("MESH_HIDE_1", "CurDrawableHideSubObject", "hide", "Object GondorHero"),
        (
            "MESH_SHOW_PERM",
            "CurDrawableShowSubObjectPermanently",
            "show",
            "Object GondorHero",
        ),
        (
            "MESH_HIDE_PERM",
            "CurDrawableHideSubObjectPermanently",
            "hide",
            "Object GondorHero",
        ),
        ("MESH_OBJ_SHOW", "ObjectShowSubObjectPermanently", "show", None),
        ("MESH_OBJ_HIDE", "ObjectHideSubObjectPermanently", "hide", None),
    }

    # Fatal LuaError (standalone & embedded BeginScript depth limits) vs non-fatal syntax errors (no double reporting)
    err_ws = tmp_path / "lua_err_ws"
    (err_ws / "data" / "ini").mkdir(parents=True)
    (err_ws / "data" / "scripts").mkdir(parents=True)
    (err_ws / "data" / "scripts" / "malformed.lua").write_text(
        "local x = a % b\n", encoding="utf-8"
    )
    deep_block = "if x then\n" * (lua.MAX_LUA_DEPTH + 5) + "end\n" * (
        lua.MAX_LUA_DEPTH + 5
    )
    (err_ws / "data" / "scripts" / "too_deep.lua").write_text(
        deep_block, encoding="utf-8"
    )
    (err_ws / "data" / "scripts" / "good.lua").write_text(
        "local ok = 1\nreturn ok\n", encoding="utf-8"
    )
    (err_ws / "data" / "ini" / "deep_embed.ini").write_text(
        "Object DeepHero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        f"{deep_block}"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )

    lenient_idx = workspace.index_workspace(err_ws, strict=False)
    assert "data/scripts/good.lua" in lenient_idx.lua_documents
    assert "data/scripts/malformed.lua" in lenient_idx.lua_documents
    assert lenient_idx.lua_documents["data/scripts/malformed.lua"].has_errors is True
    assert "data/scripts/too_deep.lua" not in lenient_idx.lua_documents

    # Non-fatal standalone syntax errors live in lua_doc.diagnostics / script_diagnostics (NOT duplicated in parse_errors)
    err_paths = {e.entry.path for e in lenient_idx.parse_errors}
    assert err_paths == {
        "data/ini/deep_embed.ini",
        "data/scripts/too_deep.lua",
    }

    # analyze_workspace skips deep BeginScript cleanly in _collect_script_diagnostics and reports malformed.lua once
    err_report = workspace.analyze_workspace(lenient_idx)
    assert {e.entry.path for e in err_report.parse_errors} == {
        "data/ini/deep_embed.ini",
        "data/scripts/too_deep.lua",
    }
    malformed_diags = [
        d
        for d in err_report.script_diagnostics
        if d.source_entry.path == "data/scripts/malformed.lua"
    ]
    assert any(d.code == "compat-modulo-operator" for d in malformed_diags)

    with pytest.raises(lua.LuaParseError):
        workspace.index_workspace(err_ws, strict=True, filter_pattern="*malformed.lua")
    with pytest.raises(lua.LuaSecurityError):
        workspace.index_workspace(err_ws, strict=True, filter_pattern="*too_deep.lua")
    with pytest.raises(lua.LuaSecurityError):
        workspace.index_workspace(err_ws, strict=True, filter_pattern="*deep_embed.ini")


def test_analyze_workspace_script_cross_references_and_tracer_lua_usage(
    tmp_path: Path,
) -> None:
    """Verify TransitionState, AnimationState, Upgrade, AudioEvent cross-refs, and trace_construct_usage in .lua."""
    ws_root = tmp_path / "xref_ws"
    ini_root = ws_root / "data" / "ini"
    scripts_root = ws_root / "data" / "scripts"
    ini_root.mkdir(parents=True)
    scripts_root.mkdir(parents=True)

    (ini_root / "gamedata.ini").write_text(
        "GameData\n    MaxUnits = 100\nEnd\n", encoding="utf-8"
    )
    (ini_root / "upgrades.ini").write_text(
        "Upgrade Upgrade_LuaOnly\n"
        "    Type = OBJECT\n"
        "End\n"
        "Upgrade Upgrade_Defined2\n"
        "    Type = OBJECT\n"
        "End\n"
        "Upgrade Upgrade_TrueOrphan\n"
        "    Type = OBJECT\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "audio.ini").write_text(
        "AudioEvent SND_DefinedEvent\n"
        "    Volume = 80\n"
        "End\n"
        "Multisound SND_DefinedMulti\n"
        "    Subsounds = SND_DefinedEvent\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "hero.ini").write_text(
        "Object GondorHero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        DefaultModelConditionState\n"
        "            Model = GUHero_SKN\n"
        "        End\n"
        "        IdleAnimationState = STATE_IDLE_BLOCK\n"
        "            StateName = STATE_IDLE_PROP\n"
        "        End\n"
        "        AnimationState = STATE_ANIM_BLOCK\n"
        "            StateName = STATE_BY_PROP\n"
        "            BeginScript\n"
        '                ; Prev == "STATE_IGNORED_SEMI"\n'
        '                // Prev == "STATE_IGNORED_SLASH"\n'
        '                -- Prev == "STATE_IGNORED_LUA"\n'
        "                local url = http://example.com\n"
        '                local txt = "escaped \\"quote\\" here" -- Prev == "STATE_IGNORED_ESC"\n'
        "                local Prev = CurDrawablePrevAnimationState()\n"
        '                if Prev == "STATE_BY_PROP" then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_ByBlockName")\n'
        '                elseif Prev == "NONE" then\n'
        '                    CurDrawableSetTransitionAnimState("NONE")\n'
        '                elseif Prev == "STATE_MISSING_EMBED_VAR" then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_ByStateName")\n'
        '                elseif "STATE_MISSING_EMBED_REV" ~= Prev then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_Missing")\n'
        "                end\n"
        '                if CurDrawablePrevAnimationState() == "STATE_ANIM_BLOCK" then\n'
        "                    CurDrawableSetTransitionAnimState(dynTransVar)\n"
        "                end\n"
        '                if "STATE_IDLE_BLOCK" == CurDrawablePrevAnimationStateName() then\n'
        '                    CurDrawablePlaySound("SND_DefinedEvent")\n'
        '                    CurDrawablePlaySound("SND_MissingEvent")\n'
        "                end\n"
        '                CurDrawableShowSubObject("BLADE")\n'
        '                UnknownHelper("ignored")\n'
        "                return txt, url\n"
        "            EndScript\n"
        "        End\n"
        "        TransitionState = TRANS_ByBlockName\n"
        "            StateName = TRANS_ByStateName\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    (scripts_root / "events.lua").write_text(
        "function OnHeroEvent(self)\n"
        '    ObjectGrantUpgrade(self, "Upgrade_LuaOnly")\n'
        '    ObjectRemoveUpgrade(self, "Upgrade_Defined2")\n'
        '    ObjectHasUpgrade(self, "Upgrade_Missing")\n'
        '    ObjectPlaySound(self, "SND_DefinedMulti")\n'
        '    ObjectPlaySound(self, "SND_MissingMulti")\n'
        "    -- comment-only line\n"
        "\n"
        "    local prevState = CurDrawablePrevAnimationStateName()\n"
        '    if prevState == "NONE" then\n'
        "        return 0\n"
        "    end\n"
        '    if CurDrawablePrevAnimationState() == "STATE_MISSING_DIRECT_LUA" then\n'
        "        return 1\n"
        "    end\n"
        '    if "STATE_MISSING_REV_LUA" == CurDrawablePrevAnimationStateName() then\n'
        "        return 2\n"
        "    end\n"
        '    if prevState == "STATE_MISSING_VAR_LUA" then\n'
        "        return 3\n"
        "    end\n"
        '    if "STATE_MISSING_VAR_REV_LUA" ~= prevState then\n'
        "        return 4\n"
        "    end\n"
        "    return 5\n"
        "end\n",
        encoding="utf-8",
    )

    idx = workspace.index_workspace(ws_root)
    report = workspace.analyze_workspace(idx)

    # Upgrade referenced only from standalone .lua must NOT be flagged as an orphan construct
    orphan_names = {(d.delimiter, d.args[0]) for d in report.orphan_constructs}
    assert ("Upgrade", "Upgrade_LuaOnly") not in orphan_names
    assert ("Upgrade", "Upgrade_Defined2") not in orphan_names
    assert ("Upgrade", "Upgrade_TrueOrphan") in orphan_names

    # trace_construct_usage finds standalone .lua references when include_scripts=True and omits when False
    lua_trace = workspace.trace_construct_usage(
        idx, "Upgrade_LuaOnly", block_class="Upgrade", include_scripts=True
    )
    assert len(lua_trace.definitions) == 1
    assert len(lua_trace.references) == 1
    ref = lua_trace.references[0]
    assert ref.name == "Upgrade_LuaOnly"
    assert ref.source_entry.path == "data/scripts/events.lua"
    assert ref.context == "script"
    assert ref.text == 'ObjectGrantUpgrade("Upgrade_LuaOnly")'
    assert ref.enclosing_construct is None
    assert ref.block_path == ()

    assert (
        workspace.trace_construct_usage(
            idx, "upgrade_luaonly", case_sensitive=True, include_scripts=True
        ).references
        == ()
    )
    assert (
        workspace.trace_construct_usage(
            idx, "Upgrade_LuaOnly", include_scripts=False
        ).references
        == ()
    )

    missing_summary = {
        (
            m.expected_kind,
            m.target_name,
            m.callee,
            m.source_entry.path,
            m.enclosing_construct,
        )
        for m in report.missing_script_references
    }
    assert missing_summary == {
        (
            "TransitionState",
            "TRANS_Missing",
            "CurDrawableSetTransitionAnimState",
            "data/ini/hero.ini",
            "Object GondorHero",
        ),
        (
            "AudioEvent",
            "SND_MissingEvent",
            "CurDrawablePlaySound",
            "data/ini/hero.ini",
            "Object GondorHero",
        ),
        (
            "AnimationState",
            "STATE_MISSING_EMBED_VAR",
            "CurDrawablePrevAnimationState",
            "data/ini/hero.ini",
            "Object GondorHero",
        ),
        (
            "AnimationState",
            "STATE_MISSING_EMBED_REV",
            "CurDrawablePrevAnimationState",
            "data/ini/hero.ini",
            "Object GondorHero",
        ),
        (
            "Upgrade",
            "Upgrade_Missing",
            "ObjectHasUpgrade",
            "data/scripts/events.lua",
            None,
        ),
        (
            "AudioEvent",
            "SND_MissingMulti",
            "ObjectPlaySound",
            "data/scripts/events.lua",
            None,
        ),
        (
            "AnimationState",
            "STATE_MISSING_DIRECT_LUA",
            "CurDrawablePrevAnimationState",
            "data/scripts/events.lua",
            None,
        ),
        (
            "AnimationState",
            "STATE_MISSING_REV_LUA",
            "CurDrawablePrevAnimationStateName",
            "data/scripts/events.lua",
            None,
        ),
        (
            "AnimationState",
            "STATE_MISSING_VAR_LUA",
            "CurDrawablePrevAnimationStateName",
            "data/scripts/events.lua",
            None,
        ),
        (
            "AnimationState",
            "STATE_MISSING_VAR_REV_LUA",
            "CurDrawablePrevAnimationStateName",
            "data/scripts/events.lua",
            None,
        ),
    }

    # include_scripts=False suppresses script cross-refs and restores Upgrade_LuaOnly as orphan
    no_scripts_report = workspace.analyze_workspace(ws_root, include_scripts=False)
    assert no_scripts_report.missing_script_references == ()
    assert no_scripts_report.script_diagnostics == ()
    no_script_orphans = {
        (d.delimiter, d.args[0]) for d in no_scripts_report.orphan_constructs
    }
    assert ("Upgrade", "Upgrade_LuaOnly") in no_script_orphans


def test_lua_token_scanner_long_brackets_scopes_reassignment_and_members(
    tmp_path: Path,
) -> None:
    """Verify stateful Lua token scanner handles [[...]], function scopes, reassignments, members, and quoted fakes."""
    ws_root = tmp_path / "scanner_ws"
    (ws_root / "data" / "scripts").mkdir(parents=True)
    (ws_root / "data" / "scripts" / "scanner.lua").write_text(
        "function FuncA(obj)\n"
        "    local longStr = [[line one\n"
        "[[nested bracket]]\n"
        'Prev == "STATE_IGNORED_IN_LONG_BRACKET"]]\n'
        "    local fakeQuote = 'CurDrawablePrevAnimationState() == \"STATE_IGNORED_IN_QUOTE\"'\n"
        "    local Prev = CurDrawablePrevAnimationState()\n"
        "    do\n"
        "        if Prev == [[STATE_MISSING_LONG_LITERAL]] then\n"
        "            return 1\n"
        "        end\n"
        "    end\n"
        '    if obj.Prev == "STATE_IGNORED_DOT_MEMBER" then\n'
        "        return 2\n"
        "    end\n"
        '    if obj:Prev() == "STATE_IGNORED_COLON_MEMBER" then\n'
        "        return 3\n"
        "    end\n"
        '    Prev = "reassigned"\n'
        '    if Prev == "STATE_IGNORED_AFTER_REASSIGN" then\n'
        "        return 4\n"
        "    end\n"
        "    return longStr, fakeQuote\n"
        "end\n"
        "function FuncB()\n"
        '    if Prev == "STATE_IGNORED_SCOPE_LEAK" then\n'
        "        return 0\n"
        "    end\n"
        '    if "STATE_IGNORED_SCOPE_LEAK_REV" == Prev then\n'
        "        return 1\n"
        "    end\n"
        "end\n",
        encoding="utf-8",
    )

    report = workspace.analyze_workspace(ws_root)
    missing_targets = [
        (m.expected_kind, m.target_name, m.callee)
        for m in report.missing_script_references
    ]
    assert missing_targets == [
        (
            "AnimationState",
            "STATE_MISSING_LONG_LITERAL",
            "CurDrawablePrevAnimationState",
        )
    ]


def test_draw_module_scoping_and_global_fallback_for_includes_and_inheritance(
    tmp_path: Path,
) -> None:
    """Verify Draw-module state scoping flags cross-object leaks while falling back for #include, ChildObject, and patched Objects."""
    ws_root = tmp_path / "draw_scope_ws"
    ini_root = ws_root / "data" / "ini"
    (ini_root / "includes").mkdir(parents=True)

    (ini_root / "includes" / "shared_states.inc").write_text(
        "AnimationState = SHARED_INC_STATE\nEnd\n",
        encoding="utf-8",
    )
    (ini_root / "units.ini").write_text(
        "Object UnitA\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_DrawA\n"
        "        AnimationState = STATE_ONLY_IN_A\n"
        "            StateName = PROP_ONLY_IN_A\n"
        "        End\n"
        "        TransitionState = TRANS_ONLY_IN_A\n"
        "        End\n"
        "    End\n"
        "End\n"
        "Object UnitB\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_DrawB\n"
        "        AnimationState = IDLE_B\n"
        "            BeginScript\n"
        '                if CurDrawablePrevAnimationState() == "PROP_ONLY_IN_A" then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_ONLY_IN_A")\n'
        "                end\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "Object UnitWithInclude\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_DrawInc\n"
        '        #include "includes\\shared_states.inc"\n'
        "        AnimationState = IDLE_INC\n"
        "            BeginScript\n"
        '                if CurDrawablePrevAnimationState() == "PROP_ONLY_IN_A" then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_ONLY_IN_A")\n'
        "                end\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "ChildObject DerivedUnit UnitA\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_DrawChild\n"
        "        AnimationState = IDLE_CHILD\n"
        "            BeginScript\n"
        '                if CurDrawablePrevAnimationState() == "PROP_ONLY_IN_A" then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_ONLY_IN_A")\n'
        "                end\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "Object PatchedUnit\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_DrawPatch1\n"
        "        AnimationState = IDLE_PATCH\n"
        "            BeginScript\n"
        '                if CurDrawablePrevAnimationState() == "PROP_ONLY_IN_A" then\n'
        '                    CurDrawableSetTransitionAnimState("TRANS_ONLY_IN_A")\n'
        "                end\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n"
        "Object PatchedUnit\n"
        "    Side = Men\n"
        "End\n",
        encoding="utf-8",
    )

    report = workspace.analyze_workspace(ws_root)
    missing = {
        (m.expected_kind, m.target_name, m.enclosing_construct)
        for m in report.missing_script_references
    }
    assert missing == {
        ("AnimationState", "PROP_ONLY_IN_A", "Object UnitB"),
        ("TransitionState", "TRANS_ONLY_IN_A", "Object UnitB"),
    }


def test_analyze_workspace_script_diagnostics_and_report_properties(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify ScriptDiagnostic collection from standalone/embedded Lua and WorkspaceDiagnosticReport.has_errors/total_issues."""
    # Combined standalone + embedded errors and warnings, plus empty BeginScript skipped
    mixed_ws = tmp_path / "mixed_diag_ws"
    (mixed_ws / "data" / "ini").mkdir(parents=True)
    (mixed_ws / "data" / "scripts").mkdir(parents=True)
    (mixed_ws / "data" / "ini" / "hero.ini").write_text(
        "Object DiagHero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = EMPTY\n"
        "            BeginScript\n"
        "            EndScript\n"
        "        End\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        "                local unusedEmbedded = 0x10\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    (mixed_ws / "data" / "scripts" / "bad.lua").write_text(
        "local x = a % b\nCurDrawableSetTransitionAnimState()\nreturn x\n",
        encoding="utf-8",
    )

    mixed_report = workspace.analyze_workspace(mixed_ws)
    assert mixed_report.has_errors is True
    assert mixed_report.has_issues is True
    assert mixed_report.total_issues >= len(mixed_report.script_diagnostics)

    diag_tuples = {
        (d.source_entry.path, d.code, d.severity, d.is_embedded, d.enclosing_construct)
        for d in mixed_report.script_diagnostics
    }
    assert (
        "data/scripts/bad.lua",
        "compat-modulo-operator",
        "error",
        False,
        None,
    ) in diag_tuples
    assert (
        "data/scripts/bad.lua",
        "sage-api-arity",
        "warning",
        False,
        None,
    ) in diag_tuples
    assert (
        "data/ini/hero.ini",
        "compat-hex-literal",
        "error",
        True,
        "Object DiagHero",
    ) in diag_tuples
    assert (
        "data/ini/hero.ini",
        "unused-local",
        "warning",
        True,
        "Object DiagHero",
    ) in diag_tuples

    # include_scripts=False suppresses script_diagnostics
    suppressed = workspace.analyze_workspace(mixed_ws, include_scripts=False)
    assert suppressed.script_diagnostics == ()
    assert suppressed.missing_script_references == ()

    # Warning-only workspace has has_errors=False, has_issues=True, total_issues=1
    warn_only_ws = tmp_path / "warn_only_ws"
    (warn_only_ws / "data" / "scripts").mkdir(parents=True)
    (warn_only_ws / "data" / "scripts" / "warn.lua").write_text(
        "function WarnOnly()\n    local unusedVar = 1\n    return 2\nend\n",
        encoding="utf-8",
    )
    warn_report = workspace.analyze_workspace(warn_only_ws)
    assert warn_report.parse_errors == ()
    assert warn_report.missing_script_references == ()
    assert len(warn_report.script_diagnostics) == 1
    assert warn_report.script_diagnostics[0].severity == "warning"
    assert warn_report.has_errors is False
    assert warn_report.has_issues is True
    assert warn_report.total_issues == 1

    # Embedded script error only (zero parse_errors, zero missing refs) triggers has_errors=True
    embed_err_ws = tmp_path / "embed_err_ws"
    (embed_err_ws / "data" / "ini").mkdir(parents=True)
    (embed_err_ws / "data" / "ini" / "err.ini").write_text(
        "Object ErrHero\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        AnimationState = IDLE\n"
        "            BeginScript\n"
        "                local x = 0x10\n"
        "                return x\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    embed_err_report = workspace.analyze_workspace(embed_err_ws)
    assert embed_err_report.parse_errors == ()
    assert embed_err_report.missing_script_references == ()
    assert len(embed_err_report.script_diagnostics) == 1
    assert embed_err_report.script_diagnostics[0].severity == "error"
    assert embed_err_report.has_errors is True
    assert embed_err_report.total_issues == 1

    # Missing script reference only (zero parse_errors, zero script_diagnostics) triggers has_errors=True
    miss_ref_ws = tmp_path / "miss_ref_ws"
    (miss_ref_ws / "data" / "scripts").mkdir(parents=True)
    (miss_ref_ws / "data" / "scripts" / "miss.lua").write_text(
        'function Trigger()\n    CurDrawableSetTransitionAnimState("TRANS_NotDefined")\nend\n',
        encoding="utf-8",
    )
    miss_report = workspace.analyze_workspace(miss_ref_ws)
    assert miss_report.parse_errors == ()
    assert miss_report.script_diagnostics == ()
    assert len(miss_report.missing_script_references) == 1
    assert miss_report.has_errors is True
    assert miss_report.total_issues == 1

    # Defensive LuaError handler in _collect_script_diagnostics skips failing embedded BeginScript cleanly
    def _raise_lua_security(
        *_args: object, **_kwargs: object
    ) -> list[lua.LuaDiagnostic]:
        raise lua.LuaSecurityError("Simulated embedded lint security abort")

    with monkeypatch.context() as m:
        m.setattr(diagnostics_mod, "lint_lua", _raise_lua_security)
        guarded_report = workspace.analyze_workspace(embed_err_ws)
    assert guarded_report.script_diagnostics == ()
    assert guarded_report.has_errors is False
