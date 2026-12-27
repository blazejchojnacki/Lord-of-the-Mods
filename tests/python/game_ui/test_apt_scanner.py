"""
@file tests/python/game_ui/test_apt_scanner.py
@brief Exhaustive unit and security tests for lotm.game_ui (.apt and .const string/key extraction).

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import ast
import inspect
import pkgutil
import stat
import struct
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import Any

import pytest

import lotm
from lotm import game_ui
from lotm.game_ui import (
    APT_MAGIC_PREFIX,
    CONST_MAGIC,
    MAX_UI_FILE_SIZE,
    SUPPORTED_EXTENSIONS,
    AptStringReference,
    GameUiError,
    GameUiIoError,
    GameUiSecurityError,
    extract_apt_str_keys,
    extract_apt_str_keys_from_file,
    extract_apt_strings,
    extract_apt_strings_from_file,
)
from lotm.game_ui import apt as apt_module

_CONST_TYPE_STRING = 1
_CONST_TYPE_NUMBER = 4


def _build_const_payload(
    entries: list[tuple[int, int]],
    data_blob: bytes,
    *,
    apt_data_offset: int = 0,
    items_offset: int = 32,
    item_count_override: int | None = None,
) -> bytes:
    """Build a synthetic SAGE `.const` binary payload with configurable header fields."""
    count = len(entries) if item_count_override is None else item_count_override
    header = (
        CONST_MAGIC
        + b"\x00\x00"
        + struct.pack("<III", apt_data_offset, count, items_offset)
    )
    table = b"".join(
        struct.pack("<II", entry_type, value) for entry_type, value in entries
    )
    return header + table + data_blob


def test_public_exports_and_exception_hierarchy() -> None:
    """Verify lotm.game_ui public namespace exports, constants, dataclass immutability, and exceptions."""
    assert hasattr(lotm, "game_ui")
    assert "game_ui" in lotm.__all__

    expected_exports = {
        "APT_MAGIC_PREFIX",
        "CONST_MAGIC",
        "MAX_UI_FILE_SIZE",
        "SUPPORTED_EXTENSIONS",
        "AptStringReference",
        "GameUiError",
        "GameUiIoError",
        "GameUiSecurityError",
        "SourceKind",
        "extract_apt_str_keys",
        "extract_apt_str_keys_from_file",
        "extract_apt_strings",
        "extract_apt_strings_from_file",
    }
    assert set(game_ui.__all__) == expected_exports
    for symbol in expected_exports:
        assert hasattr(game_ui, symbol), f"Missing export: {symbol}"

    assert SUPPORTED_EXTENSIONS == (".apt", ".const")
    assert MAX_UI_FILE_SIZE == 64 * 1024 * 1024
    assert CONST_MAGIC == b"Apt constant file\x1a"
    assert APT_MAGIC_PREFIX == b"Apt Data:"

    assert issubclass(GameUiError, RuntimeError)
    assert issubclass(GameUiIoError, GameUiError)
    assert issubclass(GameUiSecurityError, GameUiError)

    ref = AptStringReference(
        key="APT:PlayGame",
        category="APT",
        identifier="PlayGame",
        offset=64,
        source_text="$APT:PlayGame",
        source_kind="const_pool",
    )
    with pytest.raises(FrozenInstanceError):
        ref.key = "GUI:Other"  # type: ignore[misc]


def test_game_ui_acyclic_isolation() -> None:
    """Verify lotm.game_ui does not import any sibling lotm subpackages."""
    forbidden_siblings = {
        mod.name
        for mod in pkgutil.iter_modules(lotm.__path__)
        if mod.ispkg and mod.name != "game_ui"
    } | {"_core", "cli"}
    module_paths = [Path(inspect.getfile(game_ui)), Path(inspect.getfile(apt_module))]

    for module_path in module_paths:
        tree = ast.parse(
            module_path.read_text(encoding="utf-8"), filename=str(module_path)
        )
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if parts[0] == "lotm" and len(parts) > 1:
                        assert parts[1] not in forbidden_siblings
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                parts = node.module.split(".")
                if parts[0] == "lotm" and len(parts) > 1:
                    assert parts[1] not in forbidden_siblings
                if node.level > 1:
                    assert parts[0] not in forbidden_siblings


def test_const_pool_valid_mixed_entries() -> None:
    """Verify structured .const table decoding across CP1252, quoted/prefixed strings, duplicates, and EOF."""
    num_entries = 10
    data_start = 32 + num_entries * 8

    cp1252_chunk = b"Caf\xe9 GUI:Menu\x00"
    undef_cp1252_chunk = b"Bad\x81Text\x00"
    dollar_chunk = b"$APT:PlayGame\x00"
    quoted_chunk = b'"GUI:Cancel"\x00'
    empty_chunk = b"\x00"
    eof_chunk = b"OBJECT:GondorSoldier"

    off_cp1252 = data_start
    off_undef = off_cp1252 + len(cp1252_chunk)
    off_dollar = off_undef + len(undef_cp1252_chunk)
    off_quoted = off_dollar + len(dollar_chunk)
    off_empty = off_quoted + len(quoted_chunk)
    off_eof = off_empty + len(empty_chunk)

    data_blob = (
        cp1252_chunk
        + undef_cp1252_chunk
        + dollar_chunk
        + quoted_chunk
        + empty_chunk
        + eof_chunk
    )
    total_len = data_start + len(data_blob)

    entries = [
        (_CONST_TYPE_STRING, off_cp1252),
        (_CONST_TYPE_STRING, off_undef),
        (_CONST_TYPE_NUMBER, off_dollar),
        (_CONST_TYPE_STRING, off_dollar),
        (_CONST_TYPE_STRING, off_dollar),
        (_CONST_TYPE_STRING, off_quoted),
        (_CONST_TYPE_STRING, off_empty),
        (_CONST_TYPE_STRING, total_len),
        (_CONST_TYPE_STRING, total_len + 128),
        (_CONST_TYPE_STRING, off_eof),
    ]
    payload = _build_const_payload(entries, data_blob, apt_data_offset=12)

    strings = extract_apt_strings(payload)
    assert strings == [
        (off_cp1252, "Café GUI:Menu"),
        (off_undef, "Bad\ufffdText"),
        (off_dollar, "$APT:PlayGame"),
        (off_quoted, '"GUI:Cancel"'),
        (off_eof, "OBJECT:GondorSoldier"),
    ]

    refs = extract_apt_str_keys(payload)
    assert refs == [
        AptStringReference(
            key="GUI:Menu",
            category="GUI",
            identifier="Menu",
            offset=off_cp1252,
            source_text="Café GUI:Menu",
            source_kind="const_pool",
        ),
        AptStringReference(
            key="APT:PlayGame",
            category="APT",
            identifier="PlayGame",
            offset=off_dollar,
            source_text="$APT:PlayGame",
            source_kind="const_pool",
        ),
        AptStringReference(
            key="GUI:Cancel",
            category="GUI",
            identifier="Cancel",
            offset=off_quoted,
            source_text='"GUI:Cancel"',
            source_kind="const_pool",
        ),
        AptStringReference(
            key="OBJECT:GondorSoldier",
            category="OBJECT",
            identifier="GondorSoldier",
            offset=off_eof,
            source_text="OBJECT:GondorSoldier",
            source_kind="const_pool",
        ),
    ]


def test_const_pool_zero_items_returns_empty_without_fallback() -> None:
    """Verify valid .const header with item_count=0 returns [] rather than scanning trailing bytes."""
    payload = _build_const_payload([], b"APT:TrailingIgnored\x00", items_offset=32)
    assert extract_apt_strings(payload) == []
    assert extract_apt_str_keys(payload) == []


@pytest.mark.parametrize(
    ("payload", "expected_key"),
    [
        pytest.param(
            CONST_MAGIC + b"\x00\x00APT:Trunc",
            "APT:Trunc",
            id="truncated_below_32_bytes",
        ),
        pytest.param(
            _build_const_payload([], b"\x00GUI:LowOffset\x00", items_offset=0),
            "GUI:LowOffset",
            id="items_offset_zero",
        ),
        pytest.param(
            _build_const_payload([], b"\x00GUI:HeaderOverlap\x00", items_offset=24),
            "GUI:HeaderOverlap",
            id="items_offset_below_32",
        ),
        pytest.param(
            _build_const_payload([], b"\x00GUI:PastEof\x00", items_offset=4096),
            "GUI:PastEof",
            id="items_offset_past_eof",
        ),
        pytest.param(
            _build_const_payload(
                [],
                b"\x00GUI:TooManyItems\x00",
                items_offset=32,
                item_count_override=50,
            ),
            "GUI:TooManyItems",
            id="item_count_exceeds_table_space",
        ),
    ],
)
def test_const_corrupt_headers_fall_back_to_string_scan(
    payload: bytes,
    expected_key: str,
) -> None:
    """Verify malformed .const headers fall back safely to bounded ASCII string scanning."""
    strings = extract_apt_strings(payload)
    assert any(expected_key in text for _, text in strings)

    refs = extract_apt_str_keys(payload)
    matched = [ref for ref in refs if ref.key == expected_key]
    assert len(matched) == 1
    assert matched[0].source_kind == "string_scan"
    assert matched[0].offset == payload.index(expected_key.encode("ascii"))


def test_const_pointer_aliasing_amplification_nul_terminated() -> None:
    """Verify overlapping .const pointers into a NUL-terminated block abort once amplification budget is exceeded."""
    item_count = 16
    data_start = 32 + item_count * 8
    entries = [(_CONST_TYPE_STRING, data_start + idx) for idx in range(item_count)]
    payload = _build_const_payload(entries, b"A" * 1000 + b"\x00")

    with pytest.raises(GameUiSecurityError, match="amplification"):
        extract_apt_strings(payload)

    with pytest.raises(GameUiSecurityError, match="amplification"):
        extract_apt_str_keys(payload)


def test_const_pointer_aliasing_amplification_non_nul_eof_and_boundaries() -> None:
    """Verify exact amplification budget check on non-NUL EOF spans and duplicate-offset deduplication."""
    # Header (32) + 5 entries (40) + 400 non-NUL bytes = 472 bytes -> max_decoded_bytes = 1888.
    # First 4 entries at offsets 72..75 decode 400 + 399 + 398 + 397 = 1594 bytes (remaining = 294).
    data_start = 32 + 5 * 8
    data_blob = b"B" * 400
    total_len = data_start + len(data_blob)
    base_entries = [(_CONST_TYPE_STRING, data_start + idx) for idx in range(4)]

    # Offset total_len - 295 forces search_end == total_len while (total_len - entry_value) == 295 > 294.
    over_budget_payload = _build_const_payload(
        [*base_entries, (_CONST_TYPE_STRING, total_len - 295)],
        data_blob,
    )
    with pytest.raises(GameUiSecurityError, match="amplification"):
        extract_apt_strings(over_budget_payload)

    # Offset total_len - 294 consumes the exact remaining 294-byte budget without error.
    exact_budget_payload = _build_const_payload(
        [*base_entries, (_CONST_TYPE_STRING, total_len - 294)],
        data_blob,
    )
    decoded = extract_apt_strings(exact_budget_payload)
    assert len(decoded) == 5
    assert sum(len(text) for _, text in decoded) == total_len * 4

    # Identical duplicate offsets are skipped before scanning so they do not inflate decoded budget.
    dup_count = 20
    dup_data_start = 32 + dup_count * 8
    dup_payload = _build_const_payload(
        [(_CONST_TYPE_STRING, dup_data_start)] * dup_count,
        b"C" * 500 + b"\x00",
    )
    assert extract_apt_strings(dup_payload) == [(dup_data_start, "C" * 500)]


def test_apt_binary_scan_skips_magic_header_and_preserves_offsets() -> None:
    """Verify .apt scanning skips Apt Data:<ver> without false positives and preserves exact file offsets."""
    payload = (
        b"Apt Data:74\x1a\x00\x01\x02"
        b"APT:MainMenu\x00\xff\xfe"
        b"GUI:Skirmish\x00\x00\x05"
        b"OBJECT:GondorAragorn\x00\x01"
        b"$ControlBar:ConstructGondorFighter\x00"
    )

    strings = extract_apt_strings(payload)
    assert all("Apt Data" not in text for _, text in strings)
    assert strings == [
        (payload.index(b"APT:MainMenu"), "APT:MainMenu"),
        (payload.index(b"GUI:Skirmish"), "GUI:Skirmish"),
        (payload.index(b"OBJECT:GondorAragorn"), "OBJECT:GondorAragorn"),
        (
            payload.index(b"$ControlBar:ConstructGondorFighter"),
            "$ControlBar:ConstructGondorFighter",
        ),
    ]

    refs = extract_apt_str_keys(payload)
    assert refs == [
        AptStringReference(
            key="APT:MainMenu",
            category="APT",
            identifier="MainMenu",
            offset=payload.index(b"APT:MainMenu"),
            source_text="APT:MainMenu",
            source_kind="string_scan",
        ),
        AptStringReference(
            key="GUI:Skirmish",
            category="GUI",
            identifier="Skirmish",
            offset=payload.index(b"GUI:Skirmish"),
            source_text="GUI:Skirmish",
            source_kind="string_scan",
        ),
        AptStringReference(
            key="OBJECT:GondorAragorn",
            category="OBJECT",
            identifier="GondorAragorn",
            offset=payload.index(b"OBJECT:GondorAragorn"),
            source_text="OBJECT:GondorAragorn",
            source_kind="string_scan",
        ),
        AptStringReference(
            key="ControlBar:ConstructGondorFighter",
            category="ControlBar",
            identifier="ConstructGondorFighter",
            offset=payload.index(b"$ControlBar:ConstructGondorFighter"),
            source_text="$ControlBar:ConstructGondorFighter",
            source_kind="string_scan",
        ),
    ]

    # Header-only payload without trailing control bytes returns empty cleanly.
    assert extract_apt_strings(b"Apt Data:74") == []
    assert extract_apt_str_keys(b"Apt Data:74") == []


def test_headerless_empty_and_non_bytes_buffer_inputs() -> None:
    """Verify headerless binary fallback, empty payloads, and clean memoryview release on error."""
    raw = b"\x00A\x00AB\x00GUI:Play\x00"
    expected_strings = [(raw.index(b"GUI:Play"), "GUI:Play")]

    assert extract_apt_strings(raw) == expected_strings
    assert extract_apt_strings(bytearray(raw)) == expected_strings
    assert extract_apt_strings(memoryview(raw)) == expected_strings

    refs = extract_apt_str_keys(memoryview(raw))
    assert len(refs) == 1
    assert refs[0].source_kind == "string_scan"
    assert refs[0].key == "GUI:Play"

    for empty_buf in (b"", bytearray(), memoryview(b"")):
        assert extract_apt_strings(empty_buf) == []
        assert extract_apt_str_keys(empty_buf) == []

    # Verify memoryview is released cleanly when max_bytes rejects a mutable bytearray.
    mutable = bytearray(b"APT:TooLargePayload")
    with pytest.raises(GameUiSecurityError):
        extract_apt_strings(mutable, max_bytes=4)
    mutable.extend(b"_resized")
    mutable.clear()
    assert len(mutable) == 0


def test_str_key_scanner_multi_dedup_and_categories() -> None:
    """Verify multi-key extraction, per-offset case-insensitive deduplication, and category filtering."""
    multi = b"$APT:PlayGame / apt:playgame / GUI:Cancel\x00\x00APT:PlayGame\x00"
    refs = extract_apt_str_keys(multi)
    assert [(r.key, r.offset) for r in refs] == [
        ("APT:PlayGame", 0),
        ("GUI:Cancel", 0),
        ("APT:PlayGame", multi.rindex(b"APT:PlayGame")),
    ]

    mixed_cats = b"x:ignored CP:Cost _U:Under APT2_UI:Play GUI:Ok Object:Tree"
    default_refs = extract_apt_str_keys(mixed_cats)
    assert [r.key for r in default_refs] == [
        "CP:Cost",
        "_U:Under",
        "APT2_UI:Play",
        "GUI:Ok",
        "Object:Tree",
    ]

    filtered = extract_apt_str_keys(mixed_cats, categories=["gui", "OBJECT"])
    assert [r.key for r in filtered] == ["GUI:Ok", "Object:Tree"]

    single_char_cat = extract_apt_str_keys(
        b"x:item X:Custom Y:Skipped",
        categories=["X"],
    )
    assert [r.key for r in single_char_cat] == ["x:item", "X:Custom"]

    assert extract_apt_str_keys(mixed_cats, categories=()) == []


def test_str_key_scanner_rejections_and_punctuation_trimming() -> None:
    """Verify URL, Windows path, leading/chained colon, non-ASCII, and empty-identifier rejections."""
    rejected_cases = [
        b"http://example.com https://site/path URL://foo",
        rb"C:\Games\BFME D:\Mod\ui.apt",
        b":APT:Leading ::APT:DoubleLeading",
        b"A:B:C AA:BB:CC FOO:BAR:BAZ FOO:BAR.:BAZ FOO:BAR-:BAZ",
        b"GUI:... OBJECT:--- APT: GUI: ",
        b"123:DigitCat",
    ]
    for payload in rejected_cases:
        assert extract_apt_str_keys(payload) == [], f"Unexpected match in {payload!r}"

    # Non-ASCII category prefix inside a .const string is also ignored.
    const_non_ascii = _build_const_payload(
        [(_CONST_TYPE_STRING, 40)],
        b"\xc9A:AccentCat\x00",
    )
    assert extract_apt_str_keys(const_non_ascii) == []

    # Valid key following a URL in the same string is still extracted.
    after_url = extract_apt_str_keys(b"Visit https://example.com then GUI:Continue")
    assert [r.key for r in after_url] == ["GUI:Continue"]

    # Trailing dots and hyphens are trimmed cleanly from identifiers.
    trimmed = extract_apt_str_keys(b"GUI:Title. OBJECT:Hero- APT:Multi.-.")
    assert [(r.key, r.category, r.identifier) for r in trimmed] == [
        ("GUI:Title", "GUI", "Title"),
        ("OBJECT:Hero", "OBJECT", "Hero"),
        ("APT:Multi", "APT", "Multi"),
    ]


def test_file_loaders_round_trip_and_categories(tmp_path: Path) -> None:
    """Verify file-based string and key loaders round-trip .const and .apt files via Path and str."""
    const_bytes = _build_const_payload(
        [(_CONST_TYPE_STRING, 48), (_CONST_TYPE_STRING, 62)],
        b"$APT:PlayGame\x00GUI:Cancel\x00",
    )
    const_file = tmp_path / "mainmenu.const"
    const_file.write_bytes(const_bytes)

    apt_bytes = b"Apt Data:74\x1a\x00\x01OBJECT:Aragorn\x00GUI:Tooltip\x00"
    apt_file = tmp_path / "mainmenu.apt"
    apt_file.write_bytes(apt_bytes)

    assert extract_apt_strings_from_file(const_file) == [
        (48, "$APT:PlayGame"),
        (62, "GUI:Cancel"),
    ]
    assert extract_apt_strings_from_file(str(apt_file)) == [
        (apt_bytes.index(b"OBJECT:Aragorn"), "OBJECT:Aragorn"),
        (apt_bytes.index(b"GUI:Tooltip"), "GUI:Tooltip"),
    ]

    const_refs = extract_apt_str_keys_from_file(str(const_file))
    assert [(r.key, r.source_kind) for r in const_refs] == [
        ("APT:PlayGame", "const_pool"),
        ("GUI:Cancel", "const_pool"),
    ]

    apt_refs = extract_apt_str_keys_from_file(apt_file, categories=["object"])
    assert [(r.key, r.source_kind) for r in apt_refs] == [
        ("OBJECT:Aragorn", "string_scan"),
    ]


def test_max_bytes_validation_and_bounds(tmp_path: Path) -> None:
    """Verify max_bytes type/range validation and exact byte-limit boundaries."""
    sample = b"GUI:ExactSize"
    sample_file = tmp_path / "bounded.apt"
    sample_file.write_bytes(sample)

    empty_file = tmp_path / "empty.apt"
    empty_file.write_bytes(b"")

    for bad_bool in (True, False):
        with pytest.raises(TypeError, match="bool"):
            extract_apt_strings(sample, max_bytes=bad_bool)
        with pytest.raises(TypeError, match="bool"):
            extract_apt_str_keys(sample, max_bytes=bad_bool)
        with pytest.raises(TypeError, match="bool"):
            extract_apt_strings_from_file(sample_file, max_bytes=bad_bool)
        with pytest.raises(TypeError, match="bool"):
            extract_apt_str_keys_from_file(sample_file, max_bytes=bad_bool)

    for bad_limit in (-1, MAX_UI_FILE_SIZE + 1):
        with pytest.raises(ValueError, match="max_bytes"):
            extract_apt_strings(sample, max_bytes=bad_limit)
        with pytest.raises(ValueError, match="max_bytes"):
            extract_apt_str_keys(sample, max_bytes=bad_limit)
        with pytest.raises(ValueError, match="max_bytes"):
            extract_apt_strings_from_file(sample_file, max_bytes=bad_limit)
        with pytest.raises(ValueError, match="max_bytes"):
            extract_apt_str_keys_from_file(sample_file, max_bytes=bad_limit)

    # Exact byte boundary succeeds; limit - 1 fails with GameUiSecurityError.
    assert extract_apt_strings(sample, max_bytes=len(sample)) == [(0, "GUI:ExactSize")]
    assert [
        r.key
        for r in extract_apt_str_keys_from_file(sample_file, max_bytes=len(sample))
    ] == ["GUI:ExactSize"]

    with pytest.raises(GameUiSecurityError):
        extract_apt_strings(sample, max_bytes=len(sample) - 1)
    with pytest.raises(GameUiSecurityError):
        extract_apt_strings_from_file(sample_file, max_bytes=len(sample) - 1)
    with pytest.raises(GameUiSecurityError):
        extract_apt_str_keys_from_file(sample_file, max_bytes=len(sample) - 1)

    # max_bytes=0 succeeds for empty payloads/files and fails for non-empty payloads/files.
    assert extract_apt_strings(b"", max_bytes=0) == []
    assert extract_apt_strings_from_file(empty_file, max_bytes=0) == []
    assert extract_apt_str_keys_from_file(empty_file, max_bytes=0) == []
    with pytest.raises(GameUiSecurityError):
        extract_apt_strings(b"x", max_bytes=0)
    with pytest.raises(GameUiSecurityError):
        extract_apt_strings_from_file(sample_file, max_bytes=0)


def test_file_loader_io_errors_and_non_regular_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify missing files, directories, non-regular paths, and OS open errors raise GameUiIoError."""
    missing = tmp_path / "does_not_exist.apt"
    with pytest.raises(GameUiIoError):
        extract_apt_strings_from_file(missing)
    with pytest.raises(GameUiIoError):
        extract_apt_str_keys_from_file(missing)

    with pytest.raises(GameUiIoError):
        extract_apt_strings_from_file(tmp_path)

    # Windows NUL character device is not a regular file.
    with pytest.raises(GameUiIoError, match="not a regular file"):
        extract_apt_strings_from_file(Path("NUL"))

    regular_file = tmp_path / "regular.apt"
    regular_file.write_bytes(b"GUI:Hello")

    with monkeypatch.context() as ctx:
        ctx.setattr(stat, "S_ISREG", lambda _mode: False)
        with pytest.raises(GameUiIoError, match="not a regular file"):
            extract_apt_str_keys_from_file(regular_file)

    def _raise_permission_error(self: Path, *args: object, **kwargs: object) -> Any:
        raise PermissionError("Access denied")

    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "open", _raise_permission_error)
        with pytest.raises(GameUiIoError, match="Access denied"):
            extract_apt_strings_from_file(regular_file)

    def _raise_os_error(self: Path, *args: object, **kwargs: object) -> Any:
        raise OSError("Simulated I/O failure")

    with monkeypatch.context() as ctx:
        ctx.setattr(Path, "open", _raise_os_error)
        with pytest.raises(GameUiIoError, match="Simulated I/O failure"):
            extract_apt_str_keys_from_file(regular_file)


def test_non_buffer_inputs_raise_type_error() -> None:
    """Verify non-buffer objects passed to in-memory extractors raise TypeError."""
    for invalid in ("APT:PlayGame", 12345, None):
        with pytest.raises(TypeError):
            extract_apt_strings(invalid)  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            extract_apt_str_keys(invalid)  # type: ignore[arg-type]
