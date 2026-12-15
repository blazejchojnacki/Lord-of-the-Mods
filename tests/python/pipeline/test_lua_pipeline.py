"""
@file tests/python/pipeline/test_lua_pipeline.py
@brief Comprehensive tests for Lua stages, ArchiveEditor Lua session APIs, and warning suppression in lotm.pipeline.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from lotm import big, ini, lua, pipeline, strings
from lotm.pipeline.stages import _resolve_lua_format_options

_MESSY_LUA = b"function OnInit(self)\nlocal x=1+2\nreturn x\nend\n"
_CLEAN_LUA = b"function OnInit(self)\n    local x = 1 + 2\n    return x\nend\n"
_MALFORMED_LUA = b"local function helper()\n    return 1\nend\n"


def _create_lua_archive(tmp_path: Path, filename: str = "lua_mod.big") -> Path:
    """Create a synthetic BIG4 archive containing .ini, .lua, CP1252 .lua, and binary .dds entries."""
    archive_path = tmp_path / filename
    payloads = {
        "data/ini/unit.ini": (
            b"Object   GondorGuard\n"
            b"    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
            b"        AnimationState = IDLE\n"
            b"            BeginScript\n"
            b'                CurDrawableShowSubObject("SWORD")\n'
            b"            EndScript\n"
            b"        End\n"
            b"    End\n"
            b"END\n"
        ),
        "data/scripts/scripts.lua": _MESSY_LUA,
        "data/scripts/clean.lua": _CLEAN_LUA,
        "data/scripts/cp1252_script.lua": (
            b"-- \x93\xc9omer \x97 Rider\x94\nlocal v=1\nreturn v\n"
        ),
        "art/textures/blade.dds": b"DDS_PAYLOAD",
    }
    archive_path.write_bytes(big.pack_to_memory(payloads))
    return archive_path


def test_resolve_lua_format_options_precedence_and_projection() -> None:
    """Verify _resolve_lua_format_options precedence, allow_ini_comments clamping, projection, and defaults."""
    explicit_lua = lua.LuaFormatOptions(
        indent="\t", normalize_comments=True, allow_ini_comments=True
    )
    nested_lua = lua.LuaFormatOptions(
        indent="  ", coalesce_blank_lines=True, allow_ini_comments=True
    )
    ini_with_lua = ini.IniFormatOptions(
        indent="    ",
        normalize_comments=False,
        lua_options=nested_lua,
    )
    ini_without_lua = ini.IniFormatOptions(
        indent="  ",
        normalize_comments=True,
        coalesce_blank_lines=True,
        lua_options=None,
    )

    assert _resolve_lua_format_options(ini_with_lua, explicit_lua) is explicit_lua

    # Projecting from ini_options.lua_options forces allow_ini_comments=False for standalone .lua files
    from_nested = _resolve_lua_format_options(ini_with_lua, None)
    assert from_nested.indent == "  "
    assert from_nested.coalesce_blank_lines is True
    assert from_nested.allow_ini_comments is False

    projected = _resolve_lua_format_options(ini_without_lua, None)
    assert projected.indent == "  "
    assert projected.normalize_comments is True
    assert projected.coalesce_blank_lines is True
    assert projected.allow_ini_comments is False

    defaulted = _resolve_lua_format_options(None, None)
    assert defaulted == lua.LuaFormatOptions()


def test_lua_ast_stage_matching_mutation_encoding_and_warning_fallback() -> None:
    """Verify LuaAstStage protocol compliance, matching, formatting, encoding, and malformed warning fallback."""

    def append_helper(doc: lua.LuaDocument) -> None:
        doc.set_source(doc.source + "function Extra()\nreturn 42\nend\n")

    default_stage = pipeline.LuaAstStage(mutator=append_helper)
    assert isinstance(default_stage, pipeline.EntryStage)
    assert default_stage.matches("DATA\\SCRIPTS\\SCRIPTS.LUA")
    assert default_stage.matches("data/scripts/unit.lua")
    assert not default_stage.matches("data/ini/unit.ini")
    assert not default_stage.matches("lang/lotr.str")
    assert not default_stage.matches("art/icon.dds")

    # Without format_options: preserves source encoding (CP1252) and unformatted source text
    cp1252_in = b"-- \x93\xc9omer\x94\nlocal a=1\n"
    out_raw = default_stage.apply("data/scripts/cp1252.lua", cp1252_in, strict=True)
    assert b"\x93\xc9omer\x94" in out_raw
    assert b"function Extra()\nreturn 42\nend\n" in out_raw

    # With explicit format_options and allow_ini_comments=True
    formatted_stage = pipeline.LuaAstStage(
        mutator=append_helper,
        format_options=lua.LuaFormatOptions(
            indent="  ",
            normalize_operator_spacing=True,
            allow_ini_comments=True,
        ),
        allow_ini_comments=True,
        dialect="4.0",
    )
    out_fmt = formatted_stage.apply(
        "data/scripts/ini_style.lua",
        b"; SAGE INI comment\nlocal a=1\n",
        strict=True,
    )
    assert b"local a = 1\n" in out_fmt
    assert b"function Extra()\n  return 42\nend\n" in out_fmt

    # Malformed Lua with explicit format_options emits LuaScriptWarning and falls back safely
    broken_stage = pipeline.LuaAstStage(
        mutator=lambda d: d.set_source(_MALFORMED_LUA.decode("utf-8")),
        format_options=lua.LuaFormatOptions(),
    )
    with pytest.warns(lua.LuaScriptWarning, match=r"\[compat-local-function\]"):
        fallback = broken_stage.apply(
            "data/scripts/broken.lua", b"local ok = 1\n", strict=False
        )
    assert b"local function helper()" in fallback


def test_lua_format_stage_options_minify_warnings_and_strict() -> None:
    """Verify LuaFormatStage formatting, explicit options, minification, warnings, and strict error handling."""
    default_stage = pipeline.LuaFormatStage(allow_ini_comments=True, dialect="4.0")
    assert isinstance(default_stage, pipeline.EntryStage)
    assert default_stage.matches("DATA\\SCRIPTS\\AI.LUA")
    assert not default_stage.matches("data/ini/ai.ini")

    formatted_default = default_stage.apply(
        "data/scripts/ai.lua",
        b"; INI comment\nlocal x=1+2\n",
        strict=True,
    )
    assert formatted_default == b"; INI comment\nlocal x = 1 + 2\n"

    explicit_stage = pipeline.LuaFormatStage(
        options=lua.LuaFormatOptions(indent="  ", normalize_operator_spacing=True)
    )
    formatted_explicit = explicit_stage.apply(
        "data/scripts/scripts.lua", _MESSY_LUA, strict=True
    )
    assert formatted_explicit == (
        b"function OnInit(self)\n  local x = 1 + 2\n  return x\nend\n"
    )

    minify_stage = pipeline.LuaFormatStage(minify=True)
    minified = minify_stage.apply(
        "data/scripts/scripts.lua",
        b"-- strip me\nlocal a = 1\nlocal b = a + 2\nreturn b\n",
        strict=True,
    )
    assert minified == b"local a=1 local b=a+2 return b"

    # Non-strict minify on malformed Lua emits LuaScriptWarning and falls back to doc.source
    with pytest.warns(lua.LuaScriptWarning, match=r"\[compat-local-function\]"):
        minified_fallback = minify_stage.apply(
            "data/scripts/broken.lua", _MALFORMED_LUA, strict=False
        )
    assert minified_fallback == _MALFORMED_LUA

    # Non-strict malformed script emits LuaScriptWarning and returns unformatted fallback text
    with pytest.warns(lua.LuaScriptWarning, match=r"\[compat-local-function\]"):
        fallback = explicit_stage.apply(
            "data/scripts/broken.lua", _MALFORMED_LUA, strict=False
        )
    assert b"local function helper()" in fallback

    # Strict malformed script raises LuaParseError
    with pytest.raises(lua.LuaParseError):
        explicit_stage.apply("data/scripts/broken.lua", _MALFORMED_LUA, strict=True)


def test_lua_validate_stage_validate_and_lint_modes() -> None:
    """Verify LuaValidateStage across validate_lua, lint_options, fail flags, strict mode, and collector."""
    val_stage = pipeline.LuaValidateStage()
    assert isinstance(val_stage, pipeline.EntryStage)
    assert val_stage.matches("scripts/main.lua")
    assert not val_stage.matches("data/ini/main.ini")

    # Clean script passes through unchanged
    assert val_stage.apply("scripts/main.lua", _CLEAN_LUA) == _CLEAN_LUA

    # Dialect error fails by default (fail_on_error=True)
    compat_err_payload = b"local x = a % b\n"
    with pytest.raises(lua.LuaParseError, match=r"compat-modulo-operator"):
        val_stage.apply("scripts/err.lua", compat_err_payload)

    # fail_on_error=False with collector records diagnostics and passes bytes through
    collected_errors: list[tuple[str, lua.LuaDiagnostic]] = []
    collecting_stage = pipeline.LuaValidateStage(
        fail_on_error=False,
        diagnostics=collected_errors,
    )
    assert (
        collecting_stage.apply("scripts/err.lua", compat_err_payload, strict=False)
        == compat_err_payload
    )
    assert len(collected_errors) == 1
    assert collected_errors[0][0] == "scripts/err.lua"
    assert collected_errors[0][1].code == "compat-modulo-operator"

    # strict=True overrides fail_on_error=False and raises LuaParseError
    with pytest.raises(lua.LuaParseError, match=r"compat-modulo-operator"):
        collecting_stage.apply("scripts/err.lua", compat_err_payload, strict=True)

    # lint_options clean script
    lint_opts = lua.LuaLintOptions(check_unused_locals=True, check_sage_api=True)
    lint_collector: list[tuple[str, lua.LuaDiagnostic]] = []
    lint_stage = pipeline.LuaValidateStage(
        lint_options=lint_opts,
        fail_on_warning=False,
        diagnostics=lint_collector,
    )
    assert lint_stage.apply("scripts/clean.lua", _CLEAN_LUA) == _CLEAN_LUA
    assert lint_collector == []

    # lint_options warning script collected without raising when fail_on_warning=False
    warn_payload = b"CurDrawableSetTransitionAnimState()\n"
    assert lint_stage.apply("scripts/warn.lua", warn_payload) == warn_payload
    assert len(lint_collector) == 1
    assert lint_collector[0][1].severity == "warning"
    assert lint_collector[0][1].code == "sage-api-arity"

    # fail_on_warning=True raises LuaParseError on first warning
    strict_warn_stage = pipeline.LuaValidateStage(
        lint_options=lint_opts,
        fail_on_warning=True,
    )
    with pytest.raises(lua.LuaParseError, match=r"sage-api-arity"):
        strict_warn_stage.apply("scripts/warn.lua", warn_payload)


def test_archive_editor_lua_session_lifecycle_encoding_and_persistence(
    tmp_path: Path,
    open_temp_archive: Callable[[str, bytes], big.BigArchive],
) -> None:
    """Verify ArchiveEditor Lua caching, dirty tracking, encoding, stages, removal, and packing."""
    arc_path = _create_lua_archive(tmp_path)

    with pipeline.ArchiveEditor(arc_path) as editor:
        # open_lua from archive returns cached instance and does not mark dirty
        doc1 = editor.open_lua("data/scripts/scripts.lua", strict=True)
        doc2 = editor.open_lua("DATA\\SCRIPTS\\SCRIPTS.LUA", strict=True)
        assert doc1 is doc2
        assert not editor.has_changes
        assert editor.staged_entries == []
        assert not editor.is_staged("data/scripts/scripts.lua")
        assert editor.preview_entry_bytes("data/scripts/scripts.lua") == _MESSY_LUA

        # Pass-through LuaValidateStage on clean entry must NOT mark it dirty/modified
        applied_clean = editor.apply_stage(
            pipeline.LuaValidateStage(),
            filter_pattern="*clean.lua",
            strict=True,
        )
        assert applied_clean == ["data\\scripts\\clean.lua"]
        assert not editor.has_changes
        assert not editor.is_staged("data/scripts/clean.lua")

        # Saving a patch when only untouched Lua docs are opened emits no changes
        empty_patch = editor.save_patch(tmp_path / "empty_lua_patch.big")
        assert empty_patch.modified_entries == []
        assert empty_patch.added_entries == []

        # Mutating an opened LuaDocument marks only that entry dirty; reverting clears dirty state
        original_src = doc1.source
        doc1.set_source("function OnInit(self)\n    return 99\nend\n")
        assert editor.has_changes
        assert editor.is_staged("data/scripts/scripts.lua")
        assert editor.staged_entries == ["data\\scripts\\scripts.lua"]
        assert b"return 99" in editor.preview_entry_bytes("data/scripts/scripts.lua")

        doc1.set_source(original_src)
        assert not editor.is_staged("data/scripts/scripts.lua")
        assert not editor.has_changes

        # discard() evicts cached Lua AST and fresh open_lua() yields a new instance
        doc1.set_source("return 1\n")
        assert editor.discard("data/scripts/scripts.lua") is True
        assert not editor.has_changes
        fresh_doc = editor.open_lua("data/scripts/scripts.lua", strict=True)
        assert fresh_doc is not doc1
        assert fresh_doc.source == original_src.replace("\r\n", "\n")

        # set_format_options() on .lua: lazy open, clear with None, wrong type, unsupported ext
        editor.discard("data/scripts/scripts.lua")
        editor.set_format_options(
            "data/scripts/scripts.lua",
            lua.LuaFormatOptions(indent="  ", normalize_operator_spacing=True),
        )
        assert editor.has_changes
        assert editor.is_staged("data/scripts/scripts.lua")
        assert b"  local x = 1 + 2\n" in editor.preview_entry_bytes(
            "data/scripts/scripts.lua"
        )

        editor.set_format_options("data/scripts/scripts.lua", None)
        assert not editor.is_staged("data/scripts/scripts.lua")
        assert not editor.has_changes

        wrong_lua_opt: Any = ini.IniFormatOptions()
        with pytest.raises(TypeError, match="LuaFormatOptions"):
            editor.set_format_options("data/scripts/scripts.lua", wrong_lua_opt)
        with pytest.raises(ValueError, match="only supported"):
            editor.set_format_options("art/textures/blade.dds", None)

        # set_encoding() on .lua: lazy CP1252 -> UTF-8, reset back to CP1252, unsupported ext
        editor.set_encoding("data/scripts/cp1252_script.lua", "utf-8")
        assert editor.is_staged("data/scripts/cp1252_script.lua")
        utf8_preview = editor.preview_entry_bytes("data/scripts/cp1252_script.lua")
        assert "“Éomer — Rider”".encode() in utf8_preview

        editor.set_encoding("data/scripts/cp1252_script.lua", "cp1252")
        assert not editor.is_staged("data/scripts/cp1252_script.lua")
        with pytest.raises(ValueError, match="only supported"):
            editor.set_encoding("art/textures/blade.dds", "utf-8")

        # edit_lua() without and with format_options
        editor.edit_lua(
            "data/scripts/scripts.lua",
            lambda d: d.set_source(
                "function OnInit(self)\nlocal y=2+3\nreturn y\nend\n"
            ),
        )
        assert b"local y=2+3\n" in editor.preview_entry_bytes(
            "data/scripts/scripts.lua"
        )

        editor.edit_lua(
            "data/scripts/scripts.lua",
            lambda d: d.set_source(d.source),
            format_options=lua.LuaFormatOptions(indent="  "),
        )
        assert b"  local y = 2 + 3\n" in editor.preview_entry_bytes(
            "data/scripts/scripts.lua"
        )

        # apply_stage() over a cached dirty Lua AST reads the staged dirty bytes
        applied = editor.apply_stage(
            pipeline.LuaAstStage(
                mutator=lambda d: d.set_source(d.source + "-- stamped\n"),
            ),
            filter_pattern="*scripts.lua",
            strict=True,
        )
        assert applied == ["data\\scripts\\scripts.lua"]
        stamped_preview = editor.preview_entry_bytes("data/scripts/scripts.lua")
        assert b"  local y = 2 + 3\n" in stamped_preview
        assert b"-- stamped\n" in stamped_preview

        # clear_staged() resets everything
        editor.clear_staged()
        assert not editor.has_changes

        # put_bytes -> open_lua picks up raw override; also test remove() on added Lua
        editor.put_bytes("data/scripts/temp_added.lua", b"local tmp=1\n")
        temp_doc = editor.open_lua("data/scripts/temp_added.lua", strict=True)
        assert "local tmp=1" in temp_doc.source
        assert editor.is_staged("data/scripts/temp_added.lua")
        assert editor.remove("data/scripts/temp_added.lua") is True
        assert not editor.is_staged("data/scripts/temp_added.lua")

        # Final commit state: modified base Lua, newly added Lua, untouched clean Lua with format_options_set
        editor.open_lua("data/scripts/cp1252_script.lua", strict=True)
        editor.set_format_options("data/scripts/clean.lua", lua.LuaFormatOptions())
        editor.edit_lua(
            "data/scripts/scripts.lua",
            lambda d: d.set_source("function OnInit(self)\nlocal z=7\nreturn z\nend\n"),
            format_options=lua.LuaFormatOptions(),
        )
        editor.put_bytes("data/scripts/new_hook.lua", b"function OnSpawn(self)\nend\n")
        new_doc = editor.open_lua("data/scripts/new_hook.lua", strict=True)
        new_doc.set_source("function OnSpawn(self)\n    return 1\nend\n")

        # Exercise to_patch_memory, to_memory, save_patch, and save
        patch_mem = editor.to_patch_memory()
        full_mem = editor.to_memory()
        patch_path = tmp_path / "lua_patch.big"
        full_path = tmp_path / "lua_full.big"
        patch_res = editor.save_patch(patch_path)
        full_res = editor.save(full_path)

        # Already-clean entry with format_options_set must NOT be staged in modified_entries
        assert patch_res.modified_entries == ["data\\scripts\\scripts.lua"]
        assert patch_res.added_entries == ["data\\scripts\\new_hook.lua"]
        assert full_res.modified_entries == ["data\\scripts\\scripts.lua"]
        assert full_res.added_entries == ["data\\scripts\\new_hook.lua"]

    with open_temp_archive("verify_patch_mem.big", patch_mem) as p_arc:
        assert [e.name for e in p_arc.get_entries()] == [
            "data\\scripts\\new_hook.lua",
            "data\\scripts\\scripts.lua",
        ]
        assert b"    local z = 7\n" in p_arc.read_entry("data/scripts/scripts.lua")
        assert b"return 1" in p_arc.read_entry("data/scripts/new_hook.lua")

    with open_temp_archive("verify_full_mem.big", full_mem) as f_arc:
        assert len(f_arc.get_entries()) == 6
        assert b"    local z = 7\n" in f_arc.read_entry("data/scripts/scripts.lua")

    with big.BigArchive(patch_path) as p_disk:
        assert [e.name for e in p_disk.get_entries()] == [
            "data\\scripts\\new_hook.lua",
            "data\\scripts\\scripts.lua",
        ]

    with big.BigArchive(full_path) as f_disk:
        assert len(f_disk.get_entries()) == 6
        assert f_disk.read_entry("art/textures/blade.dds") == b"DDS_PAYLOAD"


def test_archive_editor_strong_exception_safety_and_strict_cache_upgrade(
    tmp_path: Path,
) -> None:
    """Verify failed strict opens preserve put_bytes overrides and cached non-strict Lua rejects strict re-open."""
    arc_path = _create_lua_archive(tmp_path)

    with pipeline.ArchiveEditor(arc_path) as editor:
        # Strong exception safety on open_ini from malformed put_bytes override
        bad_ini = b"Object Broken\nEnd\nEnd\n"
        editor.put_bytes("data/ini/bad.ini", bad_ini)
        with pytest.raises(ini.IniParseError):
            editor.open_ini("data/ini/bad.ini", strict=True)
        assert editor.is_staged("data/ini/bad.ini")
        assert editor.preview_entry_bytes("data/ini/bad.ini") == bad_ini

        # Strong exception safety on open_str from malformed put_bytes override
        bad_str = b'Orphaned\nOBJECT:Ok\n    "Ok"\nEnd\n'
        editor.put_bytes("lang/bad.str", bad_str)
        with pytest.raises(strings.StrParseError):
            editor.open_str("lang/bad.str", strict=True)
        assert editor.is_staged("lang/bad.str")
        assert editor.preview_entry_bytes("lang/bad.str") == bad_str

        # Strong exception safety on open_lua from malformed put_bytes override
        editor.put_bytes("data/scripts/bad.lua", _MALFORMED_LUA)
        with pytest.raises(lua.LuaParseError):
            editor.open_lua("data/scripts/bad.lua", strict=True)
        assert editor.is_staged("data/scripts/bad.lua")
        assert editor.preview_entry_bytes("data/scripts/bad.lua") == _MALFORMED_LUA

        # Opening non-strict caches LuaDocument with errors; subsequent strict open must raise LuaParseError
        cached_bad = editor.open_lua("data/scripts/bad.lua", strict=False)
        assert cached_bad.has_errors is True
        with pytest.raises(lua.LuaParseError):
            editor.open_lua("data/scripts/bad.lua", strict=True)


def test_archive_editor_format_entries_and_transform_archive_lua(
    tmp_path: Path,
    open_temp_archive: Callable[[str, bytes], big.BigArchive],
) -> None:
    """Verify format_entries() and transform_archive() dispatch and format .lua entries."""
    arc_path = _create_lua_archive(tmp_path)

    with pipeline.ArchiveEditor(arc_path) as editor:
        formatted = editor.format_entries(
            "*.lua",
            strict=True,
            lua_options=lua.LuaFormatOptions(indent="  "),
        )
        assert set(formatted) == {
            "data\\scripts\\clean.lua",
            "data\\scripts\\cp1252_script.lua",
            "data\\scripts\\scripts.lua",
        }
        assert b"  local x = 1 + 2\n" in editor.preview_entry_bytes(
            "data/scripts/scripts.lua"
        )

    # transform_archive() with lua_format_options alone
    lua_only_res = pipeline.transform_archive(
        arc_path,
        lua_format_options=lua.LuaFormatOptions(indent="  "),
        strict=True,
        patch_only=True,
    )
    assert lua_only_res.output_bytes is not None
    assert "data\\scripts\\scripts.lua" in lua_only_res.modified_entries
    with open_temp_archive("lua_only.big", lua_only_res.output_bytes) as arc:
        assert b"  local x = 1 + 2\n" in arc.read_entry("data/scripts/scripts.lua")

    # transform_archive() composing LuaValidateStage -> LuaFormatStage
    diags: list[tuple[str, lua.LuaDiagnostic]] = []
    staged_res = pipeline.transform_archive(
        arc_path,
        stages=[
            pipeline.LuaValidateStage(diagnostics=diags),
            pipeline.LuaFormatStage(options=lua.LuaFormatOptions(indent="    ")),
        ],
        filter_pattern="*scripts.lua",
        strict=True,
        patch_only=True,
    )
    assert diags == []
    assert staged_res.modified_entries == ["data\\scripts\\scripts.lua"]
    assert staged_res.output_bytes is not None
    with open_temp_archive("lua_staged.big", staged_res.output_bytes) as arc:
        assert arc.read_entry("data/scripts/scripts.lua") == _CLEAN_LUA


def test_archive_editor_silent_dirty_checks_vs_render_lua_script_warnings(
    tmp_path: Path,
) -> None:
    """Verify dirty-state inspection suppresses LuaScriptWarning while preview/save emit it even on unchanged fallback."""
    malformed_big = tmp_path / "malformed_scripts.big"
    malformed_ini = (
        b"Object   BrokenHero\n"
        b"    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        b"        AnimationState = IDLE\n"
        b"            BeginScript\n"
        b"                if a == 1\n"
        b"                    local function helper()\n"
        b"                        return 0xFF\n"
        b"                    end\n"
        b"            EndScript\n"
        b"        End\n"
        b"    End\n"
        b"END\n"
    )
    malformed_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/broken.ini": malformed_ini,
                "data/scripts/broken.lua": _MALFORMED_LUA,
            }
        )
    )

    with pipeline.ArchiveEditor(malformed_big) as editor:
        # Untouched malformed .lua with format_options_set: fallback matches initial_raw_hash
        editor.set_format_options("data/scripts/broken.lua", lua.LuaFormatOptions())
        with warnings.catch_warnings(record=True) as unchanged_quiet:
            warnings.simplefilter("always")
            assert editor.has_changes is False
            assert editor.is_staged("data/scripts/broken.lua") is False
            assert editor.staged_entries == []
        assert [
            w for w in unchanged_quiet if issubclass(w.category, lua.LuaScriptWarning)
        ] == []

        # preview_entry_bytes() and save_patch() MUST still warn while NOT staging unchanged entry
        with warnings.catch_warnings(record=True) as unchanged_preview:
            warnings.simplefilter("always")
            assert (
                editor.preview_entry_bytes("data/scripts/broken.lua") == _MALFORMED_LUA
            )
        assert any(
            issubclass(w.category, lua.LuaScriptWarning) for w in unchanged_preview
        )

        with warnings.catch_warnings(record=True) as unchanged_save:
            warnings.simplefilter("always")
            unchanged_res = editor.save_patch(tmp_path / "unchanged_fallback.big")
        assert unchanged_res.modified_entries == []
        assert any(issubclass(w.category, lua.LuaScriptWarning) for w in unchanged_save)

        # Now dirty both malformed INI BeginScript and malformed .lua
        editor.set_format_options(
            "data/ini/broken.ini",
            ini.IniFormatOptions(
                normalize_end_tokens=True,
                normalize_header_spacing=True,
                format_scripts=True,
            ),
        )
        broken_lua = editor.open_lua("data/scripts/broken.lua", strict=False)
        broken_lua.set_source(broken_lua.source + "-- edited\n")

        # Dirty-state queries must emit ZERO LuaScriptWarnings
        with warnings.catch_warnings(record=True) as quiet_caught:
            warnings.simplefilter("always")
            assert editor.has_changes is True
            assert editor.is_staged("data/ini/broken.ini") is True
            assert editor.is_staged("data/scripts/broken.lua") is True
            assert editor.staged_entries == [
                "data\\ini\\broken.ini",
                "data\\scripts\\broken.lua",
            ]

        quiet_lua_warnings = [
            w for w in quiet_caught if issubclass(w.category, lua.LuaScriptWarning)
        ]
        assert quiet_lua_warnings == []

        # Explicit preview_entry_bytes() MUST emit LuaScriptWarning for both INI and Lua entries
        with warnings.catch_warnings(record=True) as ini_caught:
            warnings.simplefilter("always")
            _ = editor.preview_entry_bytes("data/ini/broken.ini")
        assert any(issubclass(w.category, lua.LuaScriptWarning) for w in ini_caught)

        with warnings.catch_warnings(record=True) as lua_caught:
            warnings.simplefilter("always")
            _ = editor.preview_entry_bytes("data/scripts/broken.lua")
        assert any(issubclass(w.category, lua.LuaScriptWarning) for w in lua_caught)

        # to_patch_memory() MUST also emit LuaScriptWarning when serialising dirty malformed entries
        with warnings.catch_warnings(record=True) as patch_caught:
            warnings.simplefilter("always")
            patch_bytes = editor.to_patch_memory()
        assert len(patch_bytes) > 0
        patch_lua_warnings = [
            w for w in patch_caught if issubclass(w.category, lua.LuaScriptWarning)
        ]
        assert len(patch_lua_warnings) >= 2
