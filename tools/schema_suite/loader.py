"""
@file tools/schema_suite/loader.py
@brief Schema header parser, editable Python schema exporter, and candidate schema loader.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from lotm.ini import DelimiterGroup

_GROUP_HEADER_COMMENT_RE = re.compile(r"//\s*Group(?::\s*(.+)|\s+\d+(?:\s*-\s*(.+))?)$")
_GROUP_L0_DECL_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+(G_[A-Z0-9_]+|G\d+)_L0\s*="
)
_GROUP_LEVEL_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+(G_[A-Z0-9_]+|G\d+)_L(\d+)\s*=\s*"
    r"(?:compile_static_rules\s*\(\s*)?"
    r"std::to_array<std::string_view>\s*\(\s*\{(.*?)\}\s*\)\s*(?:\)\s*)?;",
    re.DOTALL,
)
_OPTIONAL_LEVEL_RE = re.compile(r"\{\s*(G_[A-Z0-9_]+|G\d+)_L(\d+)\s*,\s*true\s*\}")
_BUILTIN_GROUPS_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+BUILTIN_INI_DELIMITER_GROUPS\s*=\s*"
    r"std::to_array<SchemaGroup>\s*\(\s*\{(.*?)\}\s*\)\s*;",
    re.DOTALL,
)
_BUILTIN_GROUP_REF_RE = re.compile(r"schema_tables::(G_[A-Z0-9_]+|G\d+)")
_LINE_QUOTED_DELIM_RE = re.compile(r'^\s*"((?:\\.|[^"\\])*)"\s*,?\s*(?://\s*(.*))?$')
_NON_IDENT_RE = re.compile(r"[^A-Za-z0-9]+")


def _find_default_schema_header() -> Path:
    """Locate `include/ini/schema.hpp` by walking up from this module or the current directory."""
    starts = [Path(__file__).resolve().parent, Path.cwd().resolve()]
    for start in starts:
        for parent in (start, *start.parents):
            candidate = parent / "include" / "ini" / "schema.hpp"
            if candidate.is_file():
                return candidate
    return Path("include/ini/schema.hpp")


DEFAULT_SCHEMA_HEADER = _find_default_schema_header()


@dataclass(frozen=True)
class NamedSchemaGroup:
    """
    A named candidate delimiter group paired with its compiled C++ `DelimiterGroup`.

    Attributes
    ----------
    name : str
        Human-readable schema group name (key from `SCHEMA_GROUPS`).
    raw_levels : tuple[tuple[str, ...], ...]
        Original delimiter specifications in declaration order per nesting level.
    optional_levels : tuple[int, ...]
        Sorted schema level indices marked as optional wrapper levels.
    compiled : DelimiterGroup
        Prevalidated, compiled C++ `DelimiterGroup` handle ready for `ConstructFile`.
    """

    name: str
    raw_levels: tuple[tuple[str, ...], ...]
    optional_levels: tuple[int, ...]
    compiled: DelimiterGroup


@dataclass(frozen=True)
class CandidateSchema:
    """
    Ordered collection of named candidate schema groups loaded from a Python file.

    Attributes
    ----------
    source_path : Path
        Filesystem path of the loaded candidate schema `.py` file.
    groups : tuple[NamedSchemaGroup, ...]
        Ordered named groups in declaration order.
    """

    source_path: Path
    groups: tuple[NamedSchemaGroup, ...]

    @property
    def compiled_groups(self) -> list[DelimiterGroup]:
        """Return the ordered list of compiled C++ `DelimiterGroup` objects."""
        return [grp.compiled for grp in self.groups]


@dataclass(frozen=True)
class _ExportedGroup:
    """Internal representation of a C++ schema group extracted for Python export."""

    group_idx: int
    name: str
    header_comment: str
    levels: list[list[tuple[str, str]]]
    optional_levels: tuple[int, ...] = ()


def _strip_line_comments_outside_quotes(text: str) -> str:
    """Remove `//` comments outside double-quoted string literals."""
    out: list[str] = []
    in_quotes = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\\" and in_quotes and i + 1 < n:
            out.append(ch)
            out.append(text[i + 1])
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
            out.append(ch)
            i += 1
            continue
        if not in_quotes and ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] not in ("\n", "\r"):
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _resolve_tables_header(schema_header: Path) -> Path:
    """Resolve `schema.hpp` or fallback to sibling `schema_tables.hpp` if tables are split."""
    header_path = Path(schema_header)
    if not header_path.is_file():
        header_path = _find_default_schema_header()
    if not header_path.is_file():
        raise FileNotFoundError(
            f"schema.hpp not found at '{schema_header}'. Pass --schema-header with a valid path."
        )

    raw_text = header_path.read_text(encoding="utf-8", errors="replace")
    if _GROUP_LEVEL_ARRAY_RE.search(raw_text):
        return header_path

    sibling = header_path.with_name("schema_tables.hpp")
    if sibling.is_file():
        sibling_text = sibling.read_text(encoding="utf-8", errors="replace")
        if _GROUP_LEVEL_ARRAY_RE.search(sibling_text):
            return sibling

    raise ValueError(
        f"No G_<NAME>_L<m> or G<n>_L<m> constexpr schema arrays found in '{header_path}' or sibling schema_tables.hpp."
    )


def _extract_group_descriptions(raw_hpp: str) -> dict[str, str]:
    """Associate each `// Group: ...` or `// Group N - ...` comment with its following `_L0` group constant."""
    descriptions: dict[str, str] = {}
    pending_desc: str | None = None

    for line in raw_hpp.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        cmt_match = _GROUP_HEADER_COMMENT_RE.search(stripped)
        if cmt_match:
            pending_desc = (cmt_match.group(1) or cmt_match.group(2) or "").strip()
            continue
        decl_match = _GROUP_L0_DECL_RE.search(stripped)
        if decl_match:
            if pending_desc is not None:
                descriptions[decl_match.group(1)] = pending_desc
            pending_desc = None
            continue
        if not stripped.startswith("//"):
            pending_desc = None

    return descriptions


def _derive_group_key(const_name: str, raw_desc: str, used_keys: set[str]) -> str:
    """Use named `G_<NAME>` constants directly as dictionary keys, deriving slugs for legacy `G<N>`."""
    if const_name.startswith("G_"):
        base = const_name
    else:
        cleaned = raw_desc.strip()
        if cleaned:
            first_part = cleaned.split("(")[0].split(",")[0].strip()
            first_part = first_part.replace("ini/default/", "").replace("ini/", "")
            first_part = first_part.replace(".ini", "").replace("...", "")
            tokens = [tok for tok in _NON_IDENT_RE.split(first_part) if tok]
            slug = "".join(tok[:1].upper() + tok[1:] for tok in tokens[:4])
        else:
            slug = ""
        base = f"{const_name}_{slug}" if slug else const_name

    key = base
    suffix = 2
    while key in used_keys:
        key = f"{base}_{suffix}"
        suffix += 1
    used_keys.add(key)
    return key


def _parse_cpp_schema_groups(schema_header: Path) -> list[_ExportedGroup]:
    """Extract ordered `G_<NAME>_L<m>` (or legacy `G<n>_L<m>`) entries, optional flags, and comments."""
    resolved = _resolve_tables_header(schema_header)
    raw_hpp = resolved.read_text(encoding="utf-8", errors="replace")
    cleaned_hpp = _strip_line_comments_outside_quotes(raw_hpp)

    descriptions = _extract_group_descriptions(raw_hpp)
    optional_by_group: dict[str, set[int]] = {}
    for match in _OPTIONAL_LEVEL_RE.finditer(cleaned_hpp):
        optional_by_group.setdefault(match.group(1), set()).add(int(match.group(2)))

    groups_map: dict[str, dict[int, list[tuple[str, str]]]] = {}
    declared_order: list[str] = []
    for match in _GROUP_LEVEL_ARRAY_RE.finditer(raw_hpp):
        grp_name = match.group(1)
        lvl_idx = int(match.group(2))
        body = match.group(3)
        if grp_name not in groups_map:
            groups_map[grp_name] = {}
            declared_order.append(grp_name)
        level_entries: list[tuple[str, str]] = []
        for raw_line in body.splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            line_match = _LINE_QUOTED_DELIM_RE.match(stripped)
            if not line_match:
                continue
            delim_str = line_match.group(1).encode("utf-8").decode("unicode_escape")
            inline_cmt = (line_match.group(2) or "").strip()
            level_entries.append((delim_str, inline_cmt))
        groups_map[grp_name][lvl_idx] = level_entries

    builtin_match = _BUILTIN_GROUPS_ARRAY_RE.search(cleaned_hpp)
    group_order = (
        _BUILTIN_GROUP_REF_RE.findall(builtin_match.group(1))
        if builtin_match
        else list(declared_order)
    )
    for grp_name in declared_order:
        if grp_name not in group_order:
            group_order.append(grp_name)

    exported: list[_ExportedGroup] = []
    used_keys: set[str] = set()
    for grp_idx, grp_name in enumerate(group_order):
        lvl_dict = groups_map.get(grp_name)
        if not lvl_dict:
            continue
        max_lvl = max(lvl_dict.keys())
        ordered_levels = [lvl_dict.get(i, []) for i in range(max_lvl + 1)]
        desc = descriptions.get(grp_name, "")
        key = _derive_group_key(grp_name, desc, used_keys)
        opt_levels = tuple(sorted(optional_by_group.get(grp_name, set())))
        exported.append(
            _ExportedGroup(
                group_idx=grp_idx,
                name=key,
                header_comment=desc,
                levels=ordered_levels,
                optional_levels=opt_levels,
            )
        )
    return exported


def export_schema_python(
    output_path: str | os.PathLike[str],
    *,
    schema_header: str | os.PathLike[str] = DEFAULT_SCHEMA_HEADER,
) -> int:
    """
    Export built-in C++ schema tables into an editable, commentable Python schema file.

    Parameters
    ----------
    output_path : str | os.PathLike[str]
        Destination `.py` file path to write.
    schema_header : str | os.PathLike[str], default=DEFAULT_SCHEMA_HEADER
        Path to `include/ini/schema.hpp` (or sibling `schema_tables.hpp`).

    Returns
    -------
    int
        Number of schema groups exported.

    Raises
    ------
    FileNotFoundError
        If the C++ schema header cannot be found.
    ValueError
        If no schema group arrays are present in the header.
    """
    groups = _parse_cpp_schema_groups(Path(schema_header))
    lines: list[str] = [
        '"""',
        "Editable candidate schema generated from include/ini/schema.hpp.",
        "",
        "Modify SCHEMA_GROUPS and OPTIONAL_LEVELS freely to test renaming, fusing, splitting,",
        "optional wrapper levels, moving delimiters across levels, toggling '=', or commenting",
        "entries out with '#'.",
        "",
        "Run validation with:",
        "    python tools/test_schema_candidate.py <corpus_dir> --schema <this_file.py>",
        '"""',
        "",
        "SCHEMA_GROUPS: dict[str, list[list[str]]] = {",
    ]

    for grp in groups:
        if grp.header_comment:
            lines.append(f"    # Group {grp.group_idx}: {grp.header_comment}")
        else:
            lines.append(f"    # Group {grp.group_idx}")
        lines.append(f"    {json.dumps(grp.name)}: [")
        opt_set = set(grp.optional_levels)
        for lvl_idx, entries in enumerate(grp.levels):
            lvl_note = f"L{lvl_idx} (optional)" if lvl_idx in opt_set else f"L{lvl_idx}"
            lines.append(f"        # {lvl_note}")
            lines.append("        [")
            for delim_str, inline_cmt in entries:
                encoded = json.dumps(delim_str)
                if inline_cmt:
                    lines.append(f"            {encoded},  # {inline_cmt}")
                else:
                    lines.append(f"            {encoded},")
            lines.append("        ],")
        lines.append("    ],")

    lines.append("}")
    lines.append("")
    lines.append("OPTIONAL_LEVELS: dict[str, list[int]] = {")
    for grp in groups:
        if grp.optional_levels:
            lines.append(f"    {json.dumps(grp.name)}: {list(grp.optional_levels)},")
    lines.append("}")
    lines.append("")

    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(lines), encoding="utf-8")
    return len(groups)


def load_candidate_schema(schema_path: str | os.PathLike[str]) -> CandidateSchema:
    """
    Dynamically load and prevalidate `SCHEMA_GROUPS` and optional `OPTIONAL_LEVELS` from a Python file.

    Parameters
    ----------
    schema_path : str | os.PathLike[str]
        Path to a `.py` file exporting `SCHEMA_GROUPS: dict[str, list[list[str]]]` and
        optionally `OPTIONAL_LEVELS: dict[str, list[int]]`.

    Returns
    -------
    CandidateSchema
        Validated and compiled named schema groups ready for static analysis and evaluation.

    Raises
    ------
    FileNotFoundError
        If `schema_path` does not exist.
    TypeError
        If `SCHEMA_GROUPS` or `OPTIONAL_LEVELS` has an invalid structure or element type.
    ValueError
        If `SCHEMA_GROUPS` is missing/empty, `OPTIONAL_LEVELS` references an unknown group,
        or any delimiter/optional level fails C++ `DelimiterGroup` prevalidation.
    """
    path = Path(schema_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Candidate schema file not found: {path}")

    spec = importlib.util.spec_from_file_location("_lotm_candidate_schema", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"Failed to load Python module spec from '{path}'.")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    missing = object()
    raw_mapping = getattr(module, "SCHEMA_GROUPS", missing)
    if raw_mapping is missing:
        raise ValueError(
            f"Candidate schema '{path}' must define a mapping named SCHEMA_GROUPS."
        )
    if not isinstance(raw_mapping, Mapping):
        raise TypeError(
            f"SCHEMA_GROUPS in '{path}' must be a mapping, got {type(raw_mapping).__name__}."
        )
    if not raw_mapping:
        raise ValueError(f"SCHEMA_GROUPS in '{path}' cannot be empty.")

    raw_optional = getattr(module, "OPTIONAL_LEVELS", {})
    if not isinstance(raw_optional, Mapping):
        raise TypeError(
            f"OPTIONAL_LEVELS in '{path}' must be a mapping of group name to list of ints."
        )

    optional_by_name: dict[str, list[int]] = {}
    for opt_group_name, opt_indices in raw_optional.items():
        if not isinstance(opt_group_name, str) or opt_group_name not in raw_mapping:
            raise ValueError(
                f"OPTIONAL_LEVELS references unknown schema group {opt_group_name!r}."
            )
        if not isinstance(opt_indices, Sequence) or isinstance(
            opt_indices, (str, bytes)
        ):
            raise TypeError(
                f"OPTIONAL_LEVELS[{opt_group_name!r}] must be a sequence of ints."
            )
        parsed_indices: list[int] = []
        for idx_val in opt_indices:
            if isinstance(idx_val, bool) or not isinstance(idx_val, int):
                raise TypeError(
                    f"OPTIONAL_LEVELS[{opt_group_name!r}] entries must be int, "
                    f"got {type(idx_val).__name__}."
                )
            if idx_val < 0:
                raise ValueError(
                    f"OPTIONAL_LEVELS[{opt_group_name!r}] cannot contain negative index {idx_val}."
                )
            parsed_indices.append(idx_val)
        optional_by_name[opt_group_name] = sorted(set(parsed_indices))

    named_groups: list[NamedSchemaGroup] = []
    for group_name, raw_levels in raw_mapping.items():
        if not isinstance(group_name, str) or not group_name.strip():
            raise TypeError(
                f"Schema group key {group_name!r} must be a non-empty string."
            )
        if not isinstance(raw_levels, Sequence) or isinstance(raw_levels, (str, bytes)):
            raise TypeError(
                f"Group '{group_name}' must map to a sequence of delimiter level lists."
            )

        materialized_levels: list[list[str]] = []
        for lvl_idx, level_seq in enumerate(raw_levels):
            if not isinstance(level_seq, Sequence) or isinstance(
                level_seq, (str, bytes)
            ):
                raise TypeError(
                    f"Group '{group_name}' level L{lvl_idx} must be a sequence of strings."
                )
            level_strs: list[str] = []
            for item_idx, item in enumerate(level_seq):
                if not isinstance(item, str):
                    raise TypeError(
                        f"Group '{group_name}' L{lvl_idx}[{item_idx}] must be str, "
                        f"got {type(item).__name__}."
                    )
                level_strs.append(item)
            materialized_levels.append(level_strs)

        opt_levels = optional_by_name.get(group_name, [])
        try:
            compiled = DelimiterGroup(materialized_levels, optional_levels=opt_levels)
        except ValueError as exc:
            raise ValueError(
                f"Invalid configuration in group '{group_name}': {exc}"
            ) from exc

        named_groups.append(
            NamedSchemaGroup(
                name=group_name,
                raw_levels=tuple(tuple(lvl) for lvl in materialized_levels),
                optional_levels=tuple(compiled.optional_levels),
                compiled=compiled,
            )
        )

    return CandidateSchema(source_path=path, groups=tuple(named_groups))
