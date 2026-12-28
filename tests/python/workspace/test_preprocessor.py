"""
@file tests/python/workspace/test_preprocessor.py
@brief Unit and integration tests for lotm.workspace sources and INC/#define preprocessor finder.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

from pathlib import Path

import pytest

import lotm
from lotm import big, ini, workspace
from lotm.workspace.preprocessor import _format_block_label, _parse_define_text
from lotm.workspace.sources import _resolve_virtual_candidate


def _create_disk_workspace(root: Path) -> Path:
    """Create a realistic SAGE disk workspace with includes, macros, cycles, and escapes."""
    ini_root = root / "data" / "ini"
    (ini_root / "includes").mkdir(parents=True)
    (ini_root / "object" / "gondor").mkdir(parents=True)
    (root / "lang").mkdir(parents=True)

    (root / "data" / "outside_secret.inc").write_text(
        "#define SECRET_VAL 999\n", encoding="utf-8"
    )
    (ini_root / "includes" / "extra_data.txt").write_text(
        "Raw helper payload\n", encoding="utf-8"
    )
    (ini_root / "includes" / "macros.inc").write_text(
        "#define HERO_HEALTH 3000 ; base hp\n"
        "#define HERO_ARMOR HERO_HEALTH\n"
        "#define BARE_FLAG\n"
        "#define\n",
        encoding="utf-8",
    )
    (ini_root / "includes" / "armor.inc").write_text(
        '#include "macros.inc"\n'
        "ArmorSet\n"
        "    Conditions = NONE\n"
        "    Armor = DEFAULT HERO_HEALTH\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "object" / "gondor" / "local_mod.inc").write_text(
        '#include "..\\..\\includes\\armor.inc"\n'
        '#include "includes\\extra_data.txt"\n'
        "Body = ActiveBody ModuleTag_LocalBody\n"
        "    MaxHealth = HERO_HEALTH\n"
        "End\n",
        encoding="utf-8",
    )
    (ini_root / "object" / "gondor" / "aragorn.ini").write_text(
        '#include "includes\\macros.inc"\n'
        '#include "local_mod.inc"\n'
        '#include "includes\\missing_file.inc"\n'
        '#include "..\\..\\..\\outside_secret.inc"\n'
        "Object HERO_HEALTH_UNIT HERO_HEALTH\n"
        "    ; HERO_HEALTH inside comment must not match\n"
        '    DisplayName = "HERO_HEALTH \\"quoted\\" text"\n'
        "    MaxHealth = HERO_HEALTH ; HERO_HEALTH trailing comment\n"
        "    SubValue = hero_health\n"
        "    Draw = W3DScriptedModelDraw ModuleTag_Draw\n"
        "        DefaultModelConditionState\n"
        "            Model = GUAragorn_SKN\n"
        "        End\n"
        "        AnimationState = MOVING\n"
        "            BeginScript\n"
        "                ; HERO_HEALTH in INI comment\n"
        "                -- HERO_HEALTH in Lua comment\n"
        "                // HERO_HEALTH in slash comment\n"
        "                URL = http://example.com -- trailing\n"
        '                Label = "HERO_HEALTH \\"ignored\\""\n'
        "                Alt = 'HERO_HEALTH \\'ignored\\''\n"
        "                CurrentHP = HERO_HEALTH\n"
        "            EndScript\n"
        "        End\n"
        "    End\n"
        "End\n",
        encoding="utf-8",
    )
    (root / "lang" / "lotr.str").write_text(
        'OBJECT:GondorAragorn\n    "Aragorn"\nEnd\n',
        encoding="utf-8",
    )
    (root / "readme.txt").write_text("Ignored non-config file\n", encoding="utf-8")
    return root


def _create_archive_pair(tmp_path: Path) -> tuple[Path, Path]:
    """Create base and override BIG4 archives covering virtual-chroot includes and overrides."""
    base_big = tmp_path / "01_base.big"
    mod_big = tmp_path / "02_mod.big"

    base_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/includes/macros.inc": (
                    b"#define BASE_DAMAGE 40\n#define SHARED_HP 1000\n"
                ),
                "data/ini/includes/armor.inc": (
                    b'#include "macros.inc"\n'
                    b"ArmorSet\n    Armor = DEFAULT SHARED_HP\nEnd\n"
                ),
                "data/ini/object/hero.ini": (
                    b'#include "includes\\armor.inc"\n'
                    b'#include "./includes//macros.inc"\n'
                    b'#include ""\n'
                    b'#include "/absolute/escape.inc"\n'
                    b'#include "C:\\drive\\escape.inc"\n'
                    b'#include "../../secret.inc"\n'
                    b'#include "../../../../../root_escape.inc"\n'
                    b'#include "includes/missing.inc"\n'
                    b"Object HeroUnit\n"
                    b"    Damage = BASE_DAMAGE\n"
                    b"    MaxHealth = SHARED_HP\n"
                    b"End\n"
                ),
                "data/secret.inc": b"#define SECRET 1\n",
                "lang/lotr.str": b'OBJECT:HeroUnit\n    "Base Hero"\nEnd\n',
                "art/textures/hero.dds": b"DDS_BINARY",
            }
        )
    )

    mod_big.write_bytes(
        big.pack_to_memory(
            {
                "data/ini/includes/macros.inc": (
                    b"#define BASE_DAMAGE 80\n#define SHARED_HP 2000\n"
                ),
                "data/ini/object/local.inc": (
                    b"Body = ActiveBody ModTag_Body\n    MaxHealth = SHARED_HP\nEnd\n"
                ),
                "data/ini/object/hero.ini": (
                    b'#include "local.inc"\n'
                    b'#include "includes\\armor.inc"\n'
                    b"Object HeroUnit\n"
                    b"    Damage = BASE_DAMAGE\n"
                    b"    MaxHealth = SHARED_HP\n"
                    b"End\n"
                ),
                "lang/lotr.str": b'OBJECT:HeroUnit\n    "Modded Hero"\nEnd\n',
                "art/textures/extra.dds": b"DDS_EXTRA",
            }
        )
    )
    return base_big, mod_big


def test_workspace_public_exports() -> None:
    """Verify lotm.workspace is exported on top-level lotm and exposes __all__."""
    assert hasattr(lotm, "workspace")
    assert "workspace" in lotm.__all__

    expected = {
        "CONSTRUCT_REFERENCE_PROPERTIES",
        "ENGINE_RESERVED_STR_CATEGORIES",
        "ENGINE_RESERVED_STR_PREFIXES",
        "ENGINE_ROOT_CLASSES",
        "EXTERNAL_ENTRYPOINT_CLASSES",
        "OBJECT_TEMPLATE_CLASSES",
        "REFERENCEABLE_CONSTRUCT_CLASSES",
        "UI_EXTENSIONS",
        "ConstructDefinition",
        "ConstructReference",
        "ConstructRole",
        "ConstructTraceResult",
        "DefineDefinition",
        "DefineRefContext",
        "DefineReference",
        "DuplicateConstructDiagnostic",
        "DuplicateDefineDiagnostic",
        "DuplicateStrDiagnostic",
        "FileIndexError",
        "GameLoadOrder",
        "IncludeReference",
        "IncludeStatus",
        "LoadLayer",
        "LoadLayerKind",
        "MAP_EXTENSIONS",
        "MissingConstructReference",
        "MissingScriptReference",
        "OverlayShadowDiagnostic",
        "PatchedChildBlock",
        "PatchedProperty",
        "PreprocessorIndex",
        "ProgressCallback",
        "PropertyOverride",
        "ResolvedFileEntry",
        "ScriptCallSite",
        "ScriptDiagnostic",
        "ScriptReferenceKind",
        "StrDefinition",
        "StrReference",
        "StrTraceResult",
        "SubObjectReference",
        "UsageContext",
        "WorkspaceCancelledError",
        "WorkspaceDiagnosticReport",
        "WorkspaceDocumentsReleasedError",
        "WorkspaceEntry",
        "WorkspaceIndex",
        "WorkspaceInput",
        "WorkspacePhase",
        "WorkspaceProgress",
        "WorkspaceSource",
        "analyze_workspace",
        "classify_construct_role",
        "collect_all_str_references",
        "find_define_references",
        "find_include_references",
        "index_preprocessor",
        "index_workspace",
        "resolve_game_load_order",
        "trace_construct_usage",
        "trace_str_usage",
    }
    assert set(workspace.__all__) == expected
    for name in expected:
        assert hasattr(workspace, name), f"Missing workspace export: {name}"


def test_workspace_source_disk_lifecycle_and_resolution(tmp_path: Path) -> None:
    """Verify WorkspaceSource over disk workspaces, custom virtual roots, and parsing."""
    ws_root = _create_disk_workspace(tmp_path / "mod_ws")

    with workspace.WorkspaceSource(ws_root) as ws:
        assert not ws.closed
        assert not ws.is_archive
        assert ws.virtual_root == (ws_root / "data" / "ini").resolve()
        assert len(ws.entries) == 6

        ini_only = ws.list_entries(extensions=(".ini",))
        assert [e.path for e in ini_only] == ["data/ini/object/gondor/aragorn.ini"]

        filtered = ws.list_entries(filter_pattern="data/ini/includes/*")
        assert [e.path for e in filtered] == [
            "data/ini/includes/armor.inc",
            "data/ini/includes/macros.inc",
        ]

        # Path resolution: workspace-relative, virtual-root-relative, dot-relative, absolute, missing
        by_rel = ws.resolve_entry_path("data/ini/includes/macros.inc")
        by_vroot = ws.resolve_entry_path("includes\\macros.inc")
        by_dot_rel = ws.resolve_entry_path("./data/ini/includes/macros.inc")
        by_abs = ws.resolve_entry_path(
            ws_root / "data" / "ini" / "includes" / "macros.inc"
        )
        assert by_rel is not None
        assert by_rel == by_vroot == by_dot_rel == by_abs
        assert ws.resolve_entry_path("does/not/exist.inc") is None
        assert ws.resolve_entry_path(tmp_path / "nonexistent.inc") is None

        # Zero-copy disk read_bytes, parse_ini, and parse_str
        raw_macros = ws.read_bytes(by_rel)
        assert b"HERO_HEALTH" in raw_macros
        doc_macros = ws.parse_ini(by_rel, strict=True)
        assert len(doc_macros) == 4

        str_entry = ws.resolve_entry_path("lang/lotr.str")
        assert str_entry is not None
        str_doc = ws.parse_str(str_entry, strict=True)
        assert str_doc.get_text("OBJECT:GondorAragorn") == "Aragorn"

        # Direct disk resolve_include coverage for IniParseError (missing) and IniSecurityError (escape)
        aragorn_entry = ws.resolve_entry_path("object/gondor/aragorn.ini")
        assert aragorn_entry is not None
        miss_entry, miss_status, miss_err = ws.resolve_include(
            ini.IncludeNode('"includes\\missing_file.inc"'), aragorn_entry
        )
        assert miss_entry is None
        assert miss_status == "missing"
        assert miss_err is not None and "not found" in miss_err

        esc_entry, esc_status, esc_err = ws.resolve_include(
            ini.IncludeNode('"..\\..\\..\\outside_secret.inc"'), aragorn_entry
        )
        assert esc_entry is None
        assert esc_status == "security_violation"
        assert esc_err is not None and "Security violation" in esc_err

    assert ws.closed
    # Calling close() again is idempotent; closed operations raise BigArchiveError
    ws.close()
    with pytest.raises(big.BigArchiveError, match="closed WorkspaceSource"), ws:
        pass
    with pytest.raises(big.BigArchiveError, match="closed WorkspaceSource"):
        ws.list_entries()

    # Relative explicit virtual_root and missing explicit virtual_root
    with workspace.WorkspaceSource(ws_root, virtual_root="data/ini/includes") as rel_ws:
        assert rel_ws.virtual_root == (ws_root / "data" / "ini" / "includes").resolve()

    with pytest.raises(FileNotFoundError, match="Virtual root directory not found"):
        workspace.WorkspaceSource(ws_root, virtual_root="data/missing_vroot")

    # Flat disk workspace without data/ini defaults virtual_root to workspace root
    flat_root = tmp_path / "flat_ws"
    flat_root.mkdir()
    (flat_root / "weapon.ini").write_text("Weapon Sword\nEnd\n", encoding="utf-8")
    with workspace.WorkspaceSource(flat_root) as flat_ws:
        assert flat_ws.virtual_root == flat_root.resolve()

    # External virtual_root outside disk_root exercises external include resolution fallback
    ext_vroot = tmp_path / "external_vroot"
    ext_vroot.mkdir()
    (ext_vroot / "shared.inc").write_text("#define EXT_MACRO 1\n", encoding="utf-8")
    ext_ws_root = tmp_path / "ext_consumer"
    ext_ws_root.mkdir()
    (ext_ws_root / "unit.ini").write_text(
        '#include "shared.inc"\nObject UnitA\nEnd\n', encoding="utf-8"
    )
    with workspace.WorkspaceSource(ext_ws_root, virtual_root=ext_vroot) as ext_ws:
        unit_entry = ext_ws.resolve_entry_path("unit.ini")
        assert unit_entry is not None
        resolved_ext, status_ext, err_ext = ext_ws.resolve_include(
            ini.IncludeNode('"shared.inc"'), unit_entry
        )
        assert status_ext == "resolved"
        assert err_ext is None
        assert resolved_ext is not None
        assert resolved_ext.disk_path == (ext_vroot / "shared.inc").resolve()


def test_workspace_source_archives_overlays_and_error_guards(tmp_path: Path) -> None:
    """Verify WorkspaceSource over .big file, BigArchive, BigOverlay, sequence, and error states."""
    base_big, mod_big = _create_archive_pair(tmp_path)

    # Single .big file path
    with workspace.WorkspaceSource(base_big) as single_ws:
        assert single_ws.is_archive
        assert single_ws.virtual_root == "data/ini"
        hero_entry = single_ws.resolve_entry_path("object/hero.ini")
        assert hero_entry is not None
        assert hero_entry.source_archive == base_big
        assert hero_entry.override_count == 0
        assert b"BASE_DAMAGE" in single_ws.read_bytes(hero_entry)

        hero_doc = single_ws.parse_ini(hero_entry, strict=True)
        assert hero_doc.find_block("Object", "HeroUnit") is not None

        str_entry = single_ws.resolve_entry_path("lang/lotr.str")
        assert str_entry is not None
        assert (
            single_ws.parse_str(str_entry, strict=True).get_text("OBJECT:HeroUnit")
            == "Base Hero"
        )

        # Missing entry lookup on archive returns None
        assert single_ws.resolve_entry_path("object/nonexistent.ini") is None

    # Ordered sequence of .big archives (overlay last-wins semantics)
    with workspace.WorkspaceSource([base_big, mod_big]) as seq_ws:
        assert seq_ws.is_archive
        str_entry = seq_ws.resolve_entry_path("lang/lotr.str")
        assert str_entry is not None
        assert str_entry.source_archive == mod_big
        assert str_entry.override_count == 1
        assert (
            seq_ws.parse_str(str_entry, strict=True).get_text("OBJECT:HeroUnit")
            == "Modded Hero"
        )

    # Flat archive without data/ini prefix and explicit virtual_root override
    flat_big = tmp_path / "flat.big"
    flat_big.write_bytes(
        big.pack_to_memory(
            {
                "macros.inc": b"#define FLAT_VAL 1\n",
                "unit.ini": b'#include "macros.inc"\n#include "../escape.inc"\nObject Flat\nEnd\n',
            }
        )
    )
    with workspace.WorkspaceSource(flat_big) as flat_arc_ws:
        assert flat_arc_ws.virtual_root == ""
        unit_e = flat_arc_ws.resolve_entry_path("unit.ini")
        assert unit_e is not None
        resolved_m, status_m, _ = flat_arc_ws.resolve_include(
            ini.IncludeNode('"macros.inc"'), unit_e
        )
        assert status_m == "resolved"
        assert resolved_m is not None
        assert resolved_m.key == "macros.inc"

        _, status_esc, err_esc = flat_arc_ws.resolve_include(
            ini.IncludeNode('"../escape.inc"'), unit_e
        )
        assert status_esc == "security_violation"
        assert err_esc is not None and "<archive_root>" in err_esc

    with workspace.WorkspaceSource(
        base_big, virtual_root="data/ini/includes"
    ) as custom_arc_ws:
        assert custom_arc_ws.virtual_root == "data/ini/includes"

    # Borrowed BigArchive / BigOverlay lifecycle & error guards
    with big.BigArchive(base_big) as arc:
        with workspace.WorkspaceSource(arc) as borrowed_ws:
            assert borrowed_ws.is_archive
        assert not arc.closed

    closed_arc = big.BigArchive(base_big)
    closed_arc.close()
    with pytest.raises(big.BigArchiveError, match="closed archive"):
        workspace.WorkspaceSource(closed_arc)

    live_arc = big.BigArchive(base_big)
    with workspace.WorkspaceSource(live_arc) as mid_closed_ws:
        live_arc.close()
        with pytest.raises(
            big.BigArchiveError, match="Underlying archive or overlay has been closed"
        ):
            mid_closed_ws.list_entries()

    with pytest.raises(FileNotFoundError, match="Workspace source not found"):
        workspace.WorkspaceSource(tmp_path / "missing_source")

    with pytest.raises(ValueError, match="cannot be empty"):
        workspace.WorkspaceSource([])

    with pytest.raises(FileNotFoundError, match="Archive not found"):
        workspace.WorkspaceSource([base_big, tmp_path / "missing.big"])


def test_preprocessor_index_disk_includes_and_defines(tmp_path: Path) -> None:
    """Verify PreprocessorIndex on disk for direct/transitive includes, chroot blocks, and #define refs."""
    ws_root = _create_disk_workspace(tmp_path / "mod_ws")
    idx = workspace.index_preprocessor(ws_root)

    assert len(idx.entries) == 6
    assert len(idx.documents) == 5
    assert idx.parse_errors == ()
    assert len(idx.includes) == 7
    assert len(idx.defines) == 4

    # Direct include lookup using workspace-relative, virtual-root-relative, dot-relative, and absolute paths
    direct_macros = idx.find_include_references("includes/macros.inc")
    assert {r.source_entry.path for r in direct_macros} == {
        "data/ini/includes/armor.inc",
        "data/ini/object/gondor/aragorn.ini",
    }
    assert idx.find_include_references("data/ini/includes/macros.inc") == direct_macros
    assert (
        idx.find_include_references("./data/ini/includes/macros.inc") == direct_macros
    )
    assert (
        idx.find_include_references(
            ws_root / "data" / "ini" / "includes" / "macros.inc"
        )
        == direct_macros
    )
    assert idx.find_include_references("includes/nonexistent.inc") == []

    # Transitive reverse lookup for macros.inc: armor.inc -> local_mod.inc -> aragorn.ini
    trans_macros = idx.find_include_references("includes/macros.inc", transitive=True)
    assert {r.source_entry.path for r in trans_macros} == {
        "data/ini/includes/armor.inc",
        "data/ini/object/gondor/local_mod.inc",
        "data/ini/object/gondor/aragorn.ini",
    }

    # Forward outgoing includes (direct and transitive)
    direct_out = idx.get_includes_for("object/gondor/aragorn.ini")
    assert len(direct_out) == 4
    trans_out = idx.get_includes_for("object/gondor/aragorn.ini", transitive=True)
    resolved_targets = {
        r.resolved_entry.path for r in trans_out if r.resolved_entry is not None
    }
    assert resolved_targets == {
        "data/ini/includes/macros.inc",
        "data/ini/object/gondor/local_mod.inc",
        "data/ini/includes/armor.inc",
        "data/ini/includes/extra_data.txt",
    }
    assert idx.get_includes_for("unknown/file.ini") == []

    # Unresolved includes classify missing vs security_violation accurately
    unresolved = idx.get_unresolved_includes()
    statuses = {r.clean_path: r.status for r in unresolved}
    assert statuses == {
        "includes/missing_file.inc": "missing",
        "../../../outside_secret.inc": "security_violation",
    }

    # Define definitions (case-insensitive, case-sensitive, and empty query)
    defs_ci = idx.find_define_definitions("hero_health")
    assert len(defs_ci) == 1
    assert defs_ci[0].name == "HERO_HEALTH"
    assert defs_ci[0].value == "3000"
    assert idx.find_define_definitions("hero_health", case_sensitive=True) == []
    assert idx.find_define_definitions("HERO_HEALTH", case_sensitive=True) == defs_ci
    assert idx.find_define_definitions("   ") == []
    assert idx.find_define_definitions("BARE_FLAG")[0].value == ""

    # Define references across statement, block_header, define_value, and script (ignoring comments/quotes/substrings)
    refs_ci = idx.find_define_references("HERO_HEALTH")
    contexts = {(r.source_entry.path, r.context, r.symbol) for r in refs_ci}
    assert contexts == {
        ("data/ini/includes/macros.inc", "define_value", "HERO_HEALTH"),
        ("data/ini/includes/armor.inc", "statement", "HERO_HEALTH"),
        ("data/ini/object/gondor/local_mod.inc", "statement", "HERO_HEALTH"),
        ("data/ini/object/gondor/aragorn.ini", "block_header", "HERO_HEALTH"),
        ("data/ini/object/gondor/aragorn.ini", "statement", "HERO_HEALTH"),
        ("data/ini/object/gondor/aragorn.ini", "statement", "hero_health"),
        ("data/ini/object/gondor/aragorn.ini", "script", "HERO_HEALTH"),
    }
    assert not any(r.symbol == "HERO_HEALTH_UNIT" for r in refs_ci)

    # Case-sensitive and include_scripts=False filtering
    refs_cs_no_scripts = idx.find_define_references(
        "HERO_HEALTH", case_sensitive=True, include_scripts=False
    )
    assert all(r.symbol == "HERO_HEALTH" for r in refs_cs_no_scripts)
    assert all(r.context != "script" for r in refs_cs_no_scripts)
    assert idx.find_define_references("   ") == []

    # One-shot convenience helpers match PreprocessorIndex results
    assert (
        workspace.find_include_references(ws_root, "includes/macros.inc")
        == direct_macros
    )
    assert workspace.find_define_references(ws_root, "HERO_HEALTH") == refs_ci


def test_preprocessor_index_archives_and_overlays(tmp_path: Path) -> None:
    """Verify PreprocessorIndex over BigArchive, BigOverlay, and open WorkspaceSource."""
    base_big, mod_big = _create_archive_pair(tmp_path)

    # Single archive checks virtual-chroot security violations and missing includes
    base_idx = workspace.index_preprocessor(base_big)
    unresolved = {r.clean_path: r.status for r in base_idx.get_unresolved_includes()}
    assert unresolved == {
        "": "missing",
        "/absolute/escape.inc": "security_violation",
        "C:/drive/escape.inc": "security_violation",
        "../../secret.inc": "security_violation",
        "../../../../../root_escape.inc": "security_violation",
        "includes/missing.inc": "missing",
    }

    macros_refs = base_idx.find_include_references("includes/macros.inc")
    assert {r.source_entry.key for r in macros_refs} == {
        "data/ini/includes/armor.inc",
        "data/ini/object/hero.ini",
    }

    # Overlay resolves overridden macros.inc and newly introduced local.inc
    with big.load_overlay([base_big, mod_big]) as overlay:
        with workspace.WorkspaceSource(overlay) as open_ws:
            ov_idx = workspace.index_preprocessor(open_ws)

        assert ov_idx.get_unresolved_includes() == []
        defs = ov_idx.find_define_definitions("BASE_DAMAGE")
        assert len(defs) == 1
        assert defs[0].value == "80"
        assert defs[0].source_entry.source_archive == mod_big

        local_refs = ov_idx.find_include_references("object/local.inc")
        assert len(local_refs) == 1
        assert local_refs[0].source_entry.key == "data/ini/object/hero.ini"

        hp_refs = ov_idx.find_define_references("SHARED_HP")
        assert {r.source_entry.key for r in hp_refs} == {
            "data/ini/includes/armor.inc",
            "data/ini/object/local.inc",
            "data/ini/object/hero.ini",
        }


def test_preprocessor_include_cycles_parse_errors_and_helpers(tmp_path: Path) -> None:
    """Verify cycle-safe include traversal, lenient/strict parse errors, and helper edge cases."""
    ws_root = tmp_path / "cycle_ws"
    ini_dir = ws_root / "data" / "ini"
    ini_dir.mkdir(parents=True)

    (ini_dir / "a.inc").write_text(
        '#include "b.inc"\n#define CYC 1\n', encoding="utf-8"
    )
    (ini_dir / "b.inc").write_text('#include "a.inc"\nDamage = CYC\n', encoding="utf-8")
    (ini_dir / "lenient_err.ini").write_text(
        "Object Broken\nEnd\nEnd\n", encoding="utf-8"
    )
    (ini_dir / "fatal_bounds.ini").write_text(
        f"Object {'X' * (ini.SAGE_MAX_BLOCK_NAME_LEN + 5)}\nEnd\n",
        encoding="utf-8",
    )

    # Lenient indexing records both non-fatal doc.errors and fatal IniError subclasses without aborting
    lenient_idx = workspace.index_preprocessor(ws_root, strict=False)
    err_files = {e.entry.path for e in lenient_idx.parse_errors}
    assert err_files == {
        "data/ini/lenient_err.ini",
        "data/ini/fatal_bounds.ini",
    }

    # Strict indexing raises IniSecurityError on fatal_bounds.ini and IniParseError on lenient_err.ini
    with pytest.raises(ini.IniSecurityError):
        workspace.index_preprocessor(ws_root, strict=True)
    with pytest.raises(ini.IniParseError):
        workspace.index_preprocessor(
            ws_root, strict=True, filter_pattern="*lenient_err.ini"
        )

    # Transitive reverse and forward traversal terminates cleanly on A <-> B cycle
    rev_cycle = lenient_idx.find_include_references("a.inc", transitive=True)
    assert {r.source_entry.path for r in rev_cycle} == {
        "data/ini/a.inc",
        "data/ini/b.inc",
    }
    fwd_cycle = lenient_idx.get_includes_for("a.inc", transitive=True)
    assert {r.source_entry.path for r in fwd_cycle} == {
        "data/ini/a.inc",
        "data/ini/b.inc",
    }

    # Internal helper edge cases (covering all _format_block_label ConstructClass and StructuredValue branches)
    assert _parse_define_text("   ") is None
    assert _parse_define_text("#define   ") is None
    assert _parse_define_text("BARE_MACRO 42") == ("BARE_MACRO", "42")
    assert _format_block_label(ini.ConstructLevel()) == "<AnonymousBlock>"
    assert _format_block_label(ini.ConstructLevel(args=["LoneArg"])) == "LoneArg"
    assert (
        _format_block_label(
            ini.ConstructLevel(delimiter="Object", args=["GondorAragorn"])
        )
        == "Object GondorAragorn"
    )
    assert (
        _format_block_label(
            ini.ConstructLevel(
                delimiter="Draw",
                has_equals=True,
                args=["W3DScriptedModelDraw", "ModuleTag_Draw"],
            )
        )
        == "Draw = W3DScriptedModelDraw ModuleTag_Draw"
    )
    assert (
        _format_block_label(
            ini.ConstructLevel(
                delimiter="OVERRIDE",
                args=["Terror_Base"],
                property="AddEmotion",
                has_equals=True,
            )
        )
        == "AddEmotion = OVERRIDE Terror_Base"
    )
    assert (
        _format_block_label(
            ini.ConstructLevel(
                delimiter="OVERRIDE",
                property="AddEmotion",
                has_equals=False,
            )
        )
        == "AddEmotion OVERRIDE"
    )
    assert (
        _format_block_label(ini.ConstructLevel(property="CustomProp", has_equals=True))
        == "CustomProp ="
    )
    assert (
        _format_block_label(ini.ConstructLevel(property="CustomProp", has_equals=False))
        == "CustomProp"
    )
    assert _resolve_virtual_candidate("data/ini", "   ", "data/ini") == (None, True)
