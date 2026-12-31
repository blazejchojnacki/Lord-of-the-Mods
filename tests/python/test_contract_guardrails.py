"""
@file tests/python/test_contract_guardrails.py
@brief Public API/documentation contract guardrails and static C++/Python hygiene checks.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ast
import importlib
import pkgutil
import re
import sys
import tomllib
import types
from pathlib import Path

import pytest

import lotm
from lotm import _core, big, game_ui, ini, lua, modstack, pipeline, strings, workspace
from lotm import hash as lotm_hash
from lotm import map as lotm_map

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
_RAW_PATH_STRING_RE = re.compile(r"\.string\s*\(\s*\)")


def _strip_cpp_comments(source: str) -> str:
    """Strip C++ line and block comments while preserving string literals and newlines."""
    out: list[str] = []
    idx = 0
    length = len(source)
    while idx < length:
        ch = source[idx]
        if ch in ('"', "'"):
            quote = ch
            out.append(ch)
            idx += 1
            while idx < length:
                cur = source[idx]
                out.append(cur)
                if cur == "\\" and idx + 1 < length:
                    out.append(source[idx + 1])
                    idx += 2
                    continue
                idx += 1
                if cur == quote or cur == "\n":
                    break
            continue
        if ch == "/" and idx + 1 < length and source[idx + 1] == "/":
            idx += 2
            while idx < length and source[idx] != "\n":
                idx += 1
            continue
        if ch == "/" and idx + 1 < length and source[idx + 1] == "*":
            out.append(" ")
            idx += 2
            while idx < length:
                if source[idx] == "*" and idx + 1 < length and source[idx + 1] == "/":
                    idx += 2
                    break
                if source[idx] == "\n":
                    out.append("\n")
                idx += 1
            continue
        out.append(ch)
        idx += 1
    return "".join(out)


def test_public_submodules_synced_with_all_and_docs() -> None:
    """Ensure every non-private lotm subpackage is exported in __all__ and documented."""
    exported = {
        name
        for name in lotm.__all__
        if isinstance(getattr(lotm, name), types.ModuleType)
    }
    discovered = {
        mod.name
        for mod in pkgutil.iter_modules(lotm.__path__)
        if mod.ispkg and not mod.name.startswith("_")
    }
    assert discovered
    assert exported == discovered

    python_api_doc = (DOCS_DIR / "python-api.md").read_text(encoding="utf-8")
    for name in sorted(discovered):
        assert f"`lotm.{name}`" in python_api_doc, (
            f"docs/python-api.md is missing entry for lotm.{name}"
        )
        api_doc = DOCS_DIR / "api" / f"{name}.md"
        assert api_doc.is_file(), f"Missing API doc: {api_doc}"


def test_core_types_and_api_docs_contract() -> None:
    """Guard EncodeResult, to_bytes, ChildDelimiterSpec, StrEntry.update, and validate_move contracts."""
    enc_res = _core.encode_text("ok\n", encoding="utf-8")
    for field in ("data", "encoding", "fell_back_to_utf8", "warning"):
        assert hasattr(enc_res, field)

    for doc_name in ("ini.md", "strings.md", "lua.md"):
        doc_text = (DOCS_DIR / "api" / doc_name).read_text(encoding="utf-8")
        assert "fell_back_to_utf8" in doc_text, (
            f"docs/api/{doc_name} must document EncodeResult.fell_back_to_utf8"
        )
        assert "strict_encoding=True" in doc_text, (
            f"docs/api/{doc_name} must document to_bytes(..., strict_encoding=True)"
        )
        assert not re.search(r"to_bytes\([^)]*strict_encoding=False", doc_text), (
            f"docs/api/{doc_name} wrongly documents strict_encoding=False as default"
        )

    group = ini.DelimiterGroup.from_builtin(0)
    specs = group.allowed_child_specs(parent_delimiter=None, level=None)
    assert isinstance(specs, list)
    for field in (
        "raw_token",
        "delimiter",
        "expects_equals",
        "is_structured_value",
        "arity",
        "is_optional_wrapper",
    ):
        assert hasattr(ini.ChildDelimiterSpec, field)

    ini_doc_text = (DOCS_DIR / "api" / "ini.md").read_text(encoding="utf-8")
    for line in ini_doc_text.splitlines():
        if "allowed_child_specs" in line:
            assert ".expected_arity" not in line
            assert ".schema_level" not in line

    entry = strings.StrEntry("OBJECT", "Hero")
    with pytest.raises(TypeError):
        entry.update(text="nope")  # type: ignore[call-arg]

    strings_doc_text = (DOCS_DIR / "api" / "strings.md").read_text(encoding="utf-8")
    update_match = re.search(r"update\([^)]*\)", strings_doc_text)
    assert update_match is not None
    assert "text=None" not in update_match.group(0)

    cf = ini.parse_ini(
        "move.ini",
        strict=False,
        file_content="Object Hero\n    Side = Men\nEnd\n",
    )
    stmt = cf.find_block("Object", "Hero")
    assert stmt is not None
    assert cf.validate_move(stmt, None) is None
    err_reason = cf.validate_move(stmt, stmt)
    assert isinstance(err_reason, str)


def test_exception_hierarchy_contract() -> None:
    """Verify public exception base classes match docs/python-api.md."""
    assert issubclass(lotm.EncodingError, ValueError)
    assert issubclass(big.BigArchiveError, RuntimeError)
    assert issubclass(big.BigEntryNotFoundError, (big.BigArchiveError, KeyError))
    assert issubclass(game_ui.GameUiError, RuntimeError)
    assert issubclass(lotm_hash.HashCancelledError, RuntimeError)
    assert issubclass(ini.IniError, ValueError)
    assert issubclass(lua.LuaError, ValueError)
    assert issubclass(lotm_map.MapError, ValueError)
    assert issubclass(lotm_map.MapParseError, lotm_map.MapError)
    assert issubclass(lotm_map.MapIoError, lotm_map.MapError)
    assert issubclass(lotm_map.MapSecurityError, lotm_map.MapError)
    assert issubclass(lotm_map.MapValidationError, lotm_map.MapError)
    assert issubclass(modstack.ModStackError, RuntimeError)
    assert issubclass(
        modstack.UnsupportedTemplateError, (modstack.ModStackError, ValueError)
    )
    assert issubclass(
        modstack.ManifestValidationError, (modstack.ModStackError, ValueError)
    )
    assert issubclass(modstack.MutableDriftError, modstack.DriftError)
    assert issubclass(modstack.ModStackCancelledError, modstack.ModStackError)
    assert issubclass(strings.StrError, ValueError)
    assert issubclass(workspace.WorkspaceCancelledError, RuntimeError)
    assert issubclass(workspace.WorkspaceDocumentsReleasedError, RuntimeError)

    python_api_doc = (DOCS_DIR / "python-api.md").read_text(encoding="utf-8")
    game_ui_line = next(
        (
            line
            for line in python_api_doc.splitlines()
            if "lotm.game_ui.GameUiError" in line
        ),
        "",
    )
    assert "RuntimeError" in game_ui_line
    assert "ValueError" not in game_ui_line


def test_all_python_modules_declare_future_annotations() -> None:
    """Ensure every Python module in src/, tests/, examples/, and tools/ imports annotations from __future__."""
    missing: list[str] = []
    for root_name in ("src", "tests", "examples", "tools"):
        root_dir = REPO_ROOT / root_name
        if not root_dir.is_dir():
            continue
        for py_file in sorted(root_dir.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            has_future = any(
                isinstance(node, ast.ImportFrom)
                and node.module == "__future__"
                and any(alias.name == "annotations" for alias in node.names)
                for node in tree.body
            )
            if not has_future:
                missing.append(py_file.relative_to(REPO_ROOT).as_posix())
    assert not missing, f"Missing 'from __future__ import annotations' in: {missing}"


def test_subpackages_do_not_reexport_submodules_in_all() -> None:
    """Ensure public domain subpackages do not leak internal submodule objects in __all__."""
    offenders: list[str] = []
    for mod in pkgutil.iter_modules(lotm.__path__):
        if not mod.ispkg or mod.name.startswith("_"):
            continue
        subpkg = importlib.import_module(f"lotm.{mod.name}")
        for sym in getattr(subpkg, "__all__", ()):
            if isinstance(getattr(subpkg, sym, None), types.ModuleType):
                offenders.append(f"lotm.{mod.name}.{sym}")
    assert not offenders, f"Submodules leaked in __all__: {offenders}"


def test_max_bytes_rejects_bool_across_domains() -> None:
    """Ensure max_bytes and hash chunk_size reject bool with TypeError across native and Python entrypoints."""
    for bad_bool in (True, False):
        with pytest.raises(TypeError):
            ini.parse_ini("a.ini", file_content=b"", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            strings.parse_str("a.str", file_content=b"", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            lua.parse_lua("a.lua", file_content=b"", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            lotm_map.open_map(b"CkMp", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            lotm_map.extract_map_references(b"CkMp", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            game_ui.extract_apt_strings(b"", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            pipeline.open_map_from_big("missing.big", "maps/a.map", max_bytes=bad_bool)
        with pytest.raises(TypeError):
            lotm_hash.xxh3_64_file("missing.bin", chunk_size=bad_bool)


def test_hash_acyclic_isolation() -> None:
    """Ensure src/lotm/hash/** imports only stdlib, __future__, and lotm._core.hash."""
    hash_dir = REPO_ROOT / "src" / "lotm" / "hash"
    assert hash_dir.is_dir()
    offenders: list[str] = []
    for py_file in sorted(hash_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if alias.name == "lotm._core.hash":
                        continue
                    if top == "lotm" or (
                        top != "__future__" and top not in sys.stdlib_module_names
                    ):
                        offenders.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 1:
                    offenders.append(
                        f"{rel}: relative import level {node.level} ({node.module})"
                    )
                elif node.level == 0 and node.module is not None:
                    top = node.module.split(".", 1)[0]
                    if node.module == "lotm._core.hash":
                        continue
                    if node.module == "lotm._core":
                        bad_names = [a.name for a in node.names if a.name != "hash"]
                        if bad_names:
                            offenders.append(
                                f"{rel}: from lotm._core import {', '.join(bad_names)}"
                            )
                        continue
                    if top == "lotm" or (
                        top != "__future__" and top not in sys.stdlib_module_names
                    ):
                        offenders.append(f"{rel}: from {node.module} import ...")
    assert not offenders, f"Disallowed imports in lotm.hash: {offenders}"


def test_modstack_acyclic_isolation() -> None:
    """Ensure src/lotm/modstack/** never imports parser, workspace, pipeline, or curator domains."""
    modstack_dir = REPO_ROOT / "src" / "lotm" / "modstack"
    assert modstack_dir.is_dir()
    allowed_lotm_prefixes = (
        "lotm._core.hash",
        "lotm._io",
        "lotm.hash",
        "lotm.modstack",
    )
    forbidden_core_submodules = frozenset({"big", "ini", "strings", "lua", "map"})
    offenders: list[str] = []
    for py_file in sorted(modstack_dir.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(REPO_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if alias.name in ("lotm", "lotm._core"):
                        offenders.append(f"{rel}: import {alias.name}")
                    elif top == "lotm":
                        if not any(
                            alias.name == p or alias.name.startswith(f"{p}.")
                            for p in allowed_lotm_prefixes
                        ):
                            offenders.append(f"{rel}: import {alias.name}")
                    elif top != "__future__" and top not in sys.stdlib_module_names:
                        offenders.append(f"{rel}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 1:
                    offenders.append(
                        f"{rel}: relative import level {node.level} ({node.module})"
                    )
                elif node.level == 0 and node.module is not None:
                    top = node.module.split(".", 1)[0]
                    if node.module == "lotm":
                        bad_names = [
                            a.name
                            for a in node.names
                            if a.name not in ("_core", "_io", "hash", "modstack")
                        ]
                        if bad_names:
                            offenders.append(
                                f"{rel}: from lotm import {', '.join(bad_names)}"
                            )
                    elif node.module == "lotm._core":
                        bad_names = [
                            a.name
                            for a in node.names
                            if a.name in forbidden_core_submodules
                        ]
                        if bad_names:
                            offenders.append(
                                f"{rel}: from lotm._core import {', '.join(bad_names)}"
                            )
                    elif top == "lotm":
                        if not any(
                            node.module == p or node.module.startswith(f"{p}.")
                            for p in allowed_lotm_prefixes
                        ):
                            offenders.append(f"{rel}: from {node.module} import ...")
                    elif top != "__future__" and top not in sys.stdlib_module_names:
                        offenders.append(f"{rel}: from {node.module} import ...")
    assert not offenders, f"Disallowed imports in lotm.modstack: {offenders}"


def test_coverage_xml_excluded_from_git_and_sdist() -> None:
    """Ensure coverage XML artifacts are gitignored and excluded from sdist packaging."""
    gitignore_lines = {
        line.strip()
        for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    sdist_exclude = set(pyproject["tool"]["scikit-build"]["sdist"]["exclude"])
    for artifact in ("coverage.xml", "cpp-coverage.xml"):
        assert artifact in gitignore_lines, f"{artifact} missing from .gitignore"
        assert artifact in sdist_exclude, (
            f"{artifact} missing from pyproject.toml sdist.exclude"
        )


def test_pyproject_ssot_contract() -> None:
    """Ensure pyproject.toml remains the consistent SSOT for version and coverage metadata."""
    pyproject = tomllib.loads(
        (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert pyproject["project"]["version"] == lotm.__version__
    assert pyproject["tool"]["coverage"]["report"]["fail_under"] == 100
    lotm_cov = pyproject["tool"]["lotm"]["coverage"]
    assert (REPO_ROOT / lotm_cov["cmake_tests"]).is_file()
    assert (REPO_ROOT / lotm_cov["coverage_log"]).is_file()


def test_cpp_tests_avoid_raw_filesystem_path_string() -> None:
    """Ensure C++ tests use lotm::core::to_utf8(...) instead of raw std::filesystem::path::string()."""
    offenders: list[str] = []
    cpp_tests_dir = REPO_ROOT / "tests" / "cpp"
    for ext in ("*.cpp", "*.hpp"):
        for cpp_file in sorted(cpp_tests_dir.rglob(ext)):
            code_only = _strip_cpp_comments(cpp_file.read_text(encoding="utf-8"))
            for lineno, line in enumerate(code_only.splitlines(), start=1):
                if _RAW_PATH_STRING_RE.search(line):
                    rel = cpp_file.relative_to(REPO_ROOT).as_posix()
                    offenders.append(f"{rel}:{lineno}: {line.strip()}")
    assert not offenders, (
        "Use lotm::core::to_utf8(...) instead of raw .string() in tests/cpp/: "
        + "; ".join(offenders)
    )
