"""
@file tools/schema_suite/loader.py
@brief Consolidated schema.hpp parser, schema catalog builder, Python exporter, and candidate loader.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from lotm.ini import DelimiterGroup

_WS_RE = re.compile(r"\s+")
_EQUALS_TOKEN_RE = re.compile(r"\s*=\s*")
_LEADING_EQUALS_RE = re.compile(r"^=\s*(.+)$")
_GROUP_HEADER_COMMENT_RE = re.compile(r"//\s*Group(?::\s*(.+)|\s+\d+(?:\s*-\s*(.+))?)$")
_GROUP_L0_DECL_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+(G_[A-Z0-9_]+|G\d+)_L0\s*="
)
_GROUP_LEVEL_HEADER_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+(G_[A-Z0-9_]+|G\d+)_L(\d+)\s*=\s*"
    r"(?:compile_static_rules\s*\(\s*)?"
    r"std::to_array<(?:RuleSpec|std::string_view)>\s*\(\s*\{",
    re.DOTALL,
)
_OPTIONAL_LEVEL_RE = re.compile(r"\{\s*(G_[A-Z0-9_]+|G\d+)_L(\d+)\s*,\s*true\s*\}")
_BUILTIN_GROUPS_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+BUILTIN_INI_DELIMITER_GROUPS\s*=\s*"
    r"std::to_array<SchemaGroup>\s*\(\s*\{(.*?)\}\s*\)\s*;",
    re.DOTALL,
)
_BUILTIN_GROUP_REF_RE = re.compile(r"schema_tables::(G_[A-Z0-9_]+|G\d+)")
_GROUP_NAMES_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+std::array<std::string_view,\s*INI_DELIMITER_GROUP_COUNT>\s+"
    r"INI_DELIMITER_GROUP_NAMES\s*=\s*\{(.*?)\}\s*;",
    re.DOTALL,
)
_QUOTED_STR_RE = re.compile(r'"((?:\\.|[^"\\])*)"')
_LINE_QUOTED_DELIM_RE = re.compile(
    r'^\s*(?:\{\s*)?"((?:\\.|[^"\\])*)"(?:\s*,\s*Arity::[A-Za-z]+)?\s*(?:\}\s*)?,?\s*(?://\s*(.*))?$'
)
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
class SchemaLocation:
    """
    Position of a delimiter in the built-in schema hierarchy (`<GroupName>:L<level>`).

    Attributes
    ----------
    group_idx : int
        Zero-based runtime index in `BUILTIN_INI_DELIMITER_GROUPS`.
    level_idx : int
        Zero-based schema nesting level within the group.
    label : str
        Compact location tag formatted as `<GroupName>:L<level>`.
    group_title : str
        Human-readable group heading including index, name, and optional description.
    group_name : str
        Canonical PascalCase `DelimiterGroup.name`.
    group_const : str
        C++ `schema_tables::G_*` identifier.
    is_optional : bool
        True if this schema level is marked as an optional wrapper level.
    """

    group_idx: int
    level_idx: int
    label: str
    group_title: str = ""
    group_name: str = ""
    group_const: str = ""
    is_optional: bool = False


@dataclass(frozen=True)
class DeclaredDelimiter:
    """
    Single declared INI/INC delimiter slot parsed from `schema.hpp`.

    Attributes
    ----------
    group_idx : int
        Zero-based runtime group index.
    group_name : str
        Canonical PascalCase group name.
    group_const : str
        C++ `schema_tables::G_*` constant name.
    group_title : str
        Formatted human-readable group heading.
    level_idx : int
        Zero-based schema nesting level index.
    decl_idx : int
        Zero-based declaration position within its level array.
    raw : str
        Original delimiter specification string as written in `schema.hpp`.
    lookup_key : str
        Case-insensitive normalized lookup key.
    is_optional : bool
        True when the owning level is an optional wrapper level.
    """

    group_idx: int
    group_name: str
    group_const: str
    group_title: str
    level_idx: int
    decl_idx: int
    raw: str
    lookup_key: str
    is_optional: bool = False


@dataclass(frozen=True)
class SchemaCatalog:
    """
    Parsed `ConstructClass` and `StructuredValue` delimiter tables from `schema.hpp`.

    Attributes
    ----------
    class_lookup : dict[str, list[SchemaLocation]]
        Maps lowercase `ConstructClass` lookup keys to their declared schema locations.
    structured_value_lookup : dict[str, tuple[str, list[SchemaLocation]]]
        Maps lowercase `StructuredValue` RHS keywords to `(canonical_display, locations)`.
    group_titles : dict[int, str]
        Maps group index to formatted human-readable heading.
    group_names : dict[int, str]
        Maps group index to canonical PascalCase group name.
    group_consts : dict[int, str]
        Maps group index to C++ constant name (`G_*`).
    group_order : tuple[str, ...]
        Ordered C++ constant names matching `BUILTIN_INI_DELIMITER_GROUPS`.
    declared_ini_entries : tuple[DeclaredDelimiter, ...]
        Flattened tuple of every declared delimiter slot in runtime order.
    declared_levels_by_group : dict[int, tuple[tuple[DeclaredDelimiter, ...], ...]]
        Per-group nested tuples of declared delimiters per level.
    ini_declaration_order : dict[tuple[int, int, str], int]
        Maps `(group_idx, level_idx, lookup_key)` to its declaration index.
    ini_declared_casing : dict[tuple[int, int, str], str]
        Maps `(group_idx, level_idx, lookup_key)` to its declared display casing.
    """

    class_lookup: dict[str, list[SchemaLocation]]
    structured_value_lookup: dict[str, tuple[str, list[SchemaLocation]]]
    group_titles: dict[int, str]
    group_names: dict[int, str]
    group_consts: dict[int, str]
    group_order: tuple[str, ...]
    declared_ini_entries: tuple[DeclaredDelimiter, ...]
    declared_levels_by_group: dict[int, tuple[tuple[DeclaredDelimiter, ...], ...]]
    ini_declaration_order: dict[tuple[int, int, str], int]
    ini_declared_casing: dict[tuple[int, int, str], str]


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
class _ParsedCppGroup:
    """Consolidated intermediate representation of a C++ schema group from `schema.hpp`."""

    group_idx: int
    group_const: str
    group_name: str
    export_key: str
    header_comment: str
    group_title: str
    levels: list[list[tuple[str, str]]]
    optional_levels: tuple[int, ...] = ()


def _collapse_ws(text: str) -> str:
    """Normalize internal whitespace runs to single spaces while preserving casing."""
    return _WS_RE.sub(" ", text.strip())


def _normalize_equals_spacing(text: str) -> str:
    """Normalize spacing around '=' to `' = '` while preserving casing."""
    return _collapse_ws(_EQUALS_TOKEN_RE.sub(" = ", text))


def _strip_all_equals_tokens(text: str) -> str:
    """Remove all standalone `'='` tokens for case-insensitive `ConstructClass` comparison."""
    norm = _normalize_equals_spacing(text)
    if not norm:
        return ""
    return " ".join(part for part in norm.split(" ") if part != "=").strip()


def _strip_template_placeholders(raw_delim: str) -> str:
    """Return the delimiter specification prefix preceding any `<placeholder>` arity tokens."""
    lt_idx = raw_delim.find("<")
    return (raw_delim[:lt_idx] if lt_idx >= 0 else raw_delim).strip()


def _normalize_lookup_key(raw_delim: str) -> str:
    """Normalize a raw delimiter specification into a case-insensitive lookup key."""
    prefix = _strip_template_placeholders(raw_delim)
    norm = _normalize_equals_spacing(prefix)
    leading = _LEADING_EQUALS_RE.match(norm)
    if leading:
        return f"= {leading.group(1).strip()}".lower()
    return _strip_all_equals_tokens(prefix).lower()


def _canonical_declared_base_name(raw_delim: str) -> str:
    """Extract the case-preserved base display name of a declared delimiter from `schema.hpp`."""
    prefix = _strip_template_placeholders(raw_delim)
    norm = _normalize_equals_spacing(prefix)
    leading = _LEADING_EQUALS_RE.match(norm)
    if leading:
        return f"= {leading.group(1).strip()}"
    return _strip_all_equals_tokens(prefix)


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


def _iter_group_level_arrays(raw_hpp: str) -> Iterator[tuple[str, int, str]]:
    """Yield `(group_const, level_idx, body_text)` using balanced-brace scanning for `RuleSpec` or `string_view` arrays."""
    n = len(raw_hpp)
    for match in _GROUP_LEVEL_HEADER_RE.finditer(raw_hpp):
        grp_const = match.group(1)
        lvl_idx = int(match.group(2))
        body_start = match.end()
        depth = 1
        in_quotes = False
        i = body_start
        while i < n and depth > 0:
            ch = raw_hpp[i]
            if in_quotes:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == '"':
                    in_quotes = False
                i += 1
                continue
            if ch == '"':
                in_quotes = True
                i += 1
                continue
            if ch == "/" and i + 1 < n and raw_hpp[i + 1] == "/":
                while i < n and raw_hpp[i] not in ("\n", "\r"):
                    i += 1
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    yield grp_const, lvl_idx, raw_hpp[body_start:i]
                    break
            i += 1


def _resolve_tables_header(schema_header: Path) -> Path:
    """Resolve `schema.hpp` or fallback to sibling `schema_tables.hpp` if tables are split."""
    header_path = Path(schema_header)
    if not header_path.is_file():
        raise FileNotFoundError(
            f"schema.hpp not found at '{schema_header}'. Pass --schema-header with a valid path."
        )

    raw_text = header_path.read_text(encoding="utf-8", errors="replace")
    if _GROUP_LEVEL_HEADER_RE.search(raw_text):
        return header_path

    sibling = header_path.with_name("schema_tables.hpp")
    if sibling.is_file():
        sibling_text = sibling.read_text(encoding="utf-8", errors="replace")
        if _GROUP_LEVEL_HEADER_RE.search(sibling_text):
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


def _extract_group_order(
    cleaned_hpp: str,
    declared_order: list[str],
) -> list[str]:
    """Extract runtime built-in group order from `BUILTIN_INI_DELIMITER_GROUPS`, falling back to declaration order."""
    builtin_match = _BUILTIN_GROUPS_ARRAY_RE.search(cleaned_hpp)
    if builtin_match:
        ordered = _BUILTIN_GROUP_REF_RE.findall(builtin_match.group(1))
        if ordered:
            return ordered
    return list(declared_order)


def _extract_group_names(cleaned_hpp: str, group_order: list[str]) -> list[str]:
    """Resolve PascalCase `DelimiterGroup.name` values matching `group_order`."""
    names_match = _GROUP_NAMES_ARRAY_RE.search(cleaned_hpp)
    if names_match:
        parsed_names = [
            q_match.group(1).encode("utf-8").decode("raw_unicode_escape")
            for q_match in _QUOTED_STR_RE.finditer(names_match.group(1))
        ]
        if len(parsed_names) == len(group_order):
            return parsed_names

    resolved: list[str] = []
    builtin_total = DelimiterGroup.builtin_count()
    for idx, const_name in enumerate(group_order):
        if idx < builtin_total:
            compiled_name = DelimiterGroup.from_builtin(idx).name
            if compiled_name:
                resolved.append(compiled_name)
                continue
        if const_name.startswith("G_"):
            resolved.append(
                "".join(part.capitalize() for part in const_name[2:].split("_") if part)
            )
        else:
            resolved.append(const_name)
    return resolved


def _format_group_title(group_idx: int, group_name: str, desc: str) -> str:
    """Format a concise group heading using `DelimiterGroup.name` and optional header context."""
    cleaned_desc = desc.strip()
    if not cleaned_desc:
        return f"Group {group_idx} — {group_name}"
    if cleaned_desc.replace(" ", "").lower() == group_name.lower():
        return f"Group {group_idx} — {group_name}"
    if cleaned_desc.lower().startswith(group_name.lower()):
        return f"Group {group_idx} — {cleaned_desc}"
    if cleaned_desc.startswith("(") and cleaned_desc.endswith(")"):
        return f"Group {group_idx} — {group_name} {cleaned_desc}"
    return f"Group {group_idx} — {group_name} ({cleaned_desc})"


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


def _parse_cpp_schema_groups(schema_header: Path) -> list[_ParsedCppGroup]:
    """Parse `schema.hpp` once into ordered C++ schema groups, levels, optional flags, names, and comments."""
    resolved = _resolve_tables_header(schema_header)
    raw_hpp = resolved.read_text(encoding="utf-8", errors="replace")
    cleaned_hpp = _strip_line_comments_outside_quotes(raw_hpp)

    descriptions = _extract_group_descriptions(raw_hpp)
    optional_by_group: dict[str, set[int]] = {}
    for match in _OPTIONAL_LEVEL_RE.finditer(cleaned_hpp):
        optional_by_group.setdefault(match.group(1), set()).add(int(match.group(2)))

    groups_map: dict[str, dict[int, list[tuple[str, str]]]] = {}
    declared_order: list[str] = []
    for grp_const, lvl_idx, body in _iter_group_level_arrays(raw_hpp):
        if grp_const not in groups_map:
            groups_map[grp_const] = {}
            declared_order.append(grp_const)
        level_entries: list[tuple[str, str]] = []
        for raw_line in body.splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("//"):
                continue
            line_match = _LINE_QUOTED_DELIM_RE.match(stripped)
            if line_match:
                delim_str = (
                    line_match.group(1).encode("utf-8").decode("raw_unicode_escape")
                )
                inline_cmt = (line_match.group(2) or "").strip()
                level_entries.append((delim_str, inline_cmt))
            else:
                code_only = _strip_line_comments_outside_quotes(stripped)
                for q_match in _QUOTED_STR_RE.finditer(code_only):
                    delim_str = (
                        q_match.group(1).encode("utf-8").decode("raw_unicode_escape")
                    )
                    level_entries.append((delim_str, ""))
        groups_map[grp_const][lvl_idx] = level_entries

    group_order = _extract_group_order(cleaned_hpp, declared_order)
    for grp_const in declared_order:
        if grp_const not in group_order:
            group_order.append(grp_const)

    resolved_group_names = _extract_group_names(cleaned_hpp, group_order)

    parsed_groups: list[_ParsedCppGroup] = []
    used_keys: set[str] = set()
    for grp_idx, grp_const in enumerate(group_order):
        lvl_dict = groups_map.get(grp_const)
        if not lvl_dict:
            continue
        max_lvl = max(lvl_dict.keys())
        ordered_levels = [lvl_dict.get(i, []) for i in range(max_lvl + 1)]
        desc = descriptions.get(grp_const, "")
        grp_name = resolved_group_names[grp_idx]
        export_key = _derive_group_key(grp_const, desc, used_keys)
        title = _format_group_title(grp_idx, grp_name, desc)
        opt_levels = tuple(sorted(optional_by_group.get(grp_const, set())))
        parsed_groups.append(
            _ParsedCppGroup(
                group_idx=grp_idx,
                group_const=grp_const,
                group_name=grp_name,
                export_key=export_key,
                header_comment=desc,
                group_title=title,
                levels=ordered_levels,
                optional_levels=opt_levels,
            )
        )
    return parsed_groups


def build_schema_catalog(
    schema_header: str | os.PathLike[str] = DEFAULT_SCHEMA_HEADER,
) -> SchemaCatalog:
    """
    Build lookup tables mapping active `G_<NAME>_L<l>` `ConstructClass` and
    `StructuredValue` delimiters from `schema.hpp` in `BUILTIN_INI_DELIMITER_GROUPS` order.

    Parameters
    ----------
    schema_header : str | os.PathLike[str], default=DEFAULT_SCHEMA_HEADER
        Path to `include/ini/schema.hpp` (or sibling `schema_tables.hpp`).

    Returns
    -------
    SchemaCatalog
        Parsed delimiter lookup tables, group metadata, and declaration order indices.

    Raises
    ------
    FileNotFoundError
        If `schema_header` cannot be located.
    ValueError
        If no schema group arrays are present in the header.
    """
    parsed_groups = _parse_cpp_schema_groups(Path(schema_header))

    group_titles: dict[int, str] = {}
    group_names: dict[int, str] = {}
    group_consts: dict[int, str] = {}
    group_order: list[str] = []
    class_lookup: dict[str, list[SchemaLocation]] = defaultdict(list)
    sv_locs: dict[str, list[SchemaLocation]] = defaultdict(list)
    sv_canonical: dict[str, str] = {}
    declared_ini_entries: list[DeclaredDelimiter] = []
    declared_levels_by_group: dict[int, tuple[tuple[DeclaredDelimiter, ...], ...]] = {}
    ini_declaration_order: dict[tuple[int, int, str], int] = {}
    ini_declared_casing: dict[tuple[int, int, str], str] = {}

    for grp in parsed_groups:
        group_idx = grp.group_idx
        grp_name = grp.group_name
        grp_const = grp.group_const
        title = grp.group_title
        opt_set = set(grp.optional_levels)

        group_titles[group_idx] = title
        group_names[group_idx] = grp_name
        group_consts[group_idx] = grp_const
        group_order.append(grp_const)

        group_level_tuples: list[tuple[DeclaredDelimiter, ...]] = []
        for level_idx, level_entries in enumerate(grp.levels):
            is_opt = level_idx in opt_set
            loc = SchemaLocation(
                group_idx=group_idx,
                level_idx=level_idx,
                label=f"{grp_name}:L{level_idx}",
                group_title=title,
                group_name=grp_name,
                group_const=grp_const,
                is_optional=is_opt,
            )
            level_declared: list[DeclaredDelimiter] = []
            for decl_idx, (raw_token, _inline_cmt) in enumerate(level_entries):
                lookup_key = _normalize_lookup_key(raw_token)
                decl = DeclaredDelimiter(
                    group_idx=group_idx,
                    group_name=grp_name,
                    group_const=grp_const,
                    group_title=title,
                    level_idx=level_idx,
                    decl_idx=decl_idx,
                    raw=raw_token,
                    lookup_key=lookup_key,
                    is_optional=is_opt,
                )
                declared_ini_entries.append(decl)
                level_declared.append(decl)

                slot_key = (group_idx, level_idx, lookup_key)
                ini_declaration_order.setdefault(slot_key, decl_idx)
                ini_declared_casing.setdefault(
                    slot_key, _canonical_declared_base_name(raw_token)
                )

                norm_token = _normalize_equals_spacing(
                    _strip_template_placeholders(raw_token)
                )
                leading_eq_match = _LEADING_EQUALS_RE.match(norm_token)
                if leading_eq_match:
                    rhs_canon = leading_eq_match.group(1).strip()
                    rhs_ci = rhs_canon.lower()
                    if rhs_ci:
                        sv_canonical.setdefault(rhs_ci, f"= {rhs_canon}")
                        if loc not in sv_locs[rhs_ci]:
                            sv_locs[rhs_ci].append(loc)
                    continue

                if lookup_key and loc not in class_lookup[lookup_key]:
                    class_lookup[lookup_key].append(loc)

            group_level_tuples.append(tuple(level_declared))
        declared_levels_by_group[group_idx] = tuple(group_level_tuples)

    structured_value_lookup = {
        rhs_ci: (sv_canonical[rhs_ci], locs) for rhs_ci, locs in sv_locs.items()
    }
    return SchemaCatalog(
        class_lookup=dict(class_lookup),
        structured_value_lookup=structured_value_lookup,
        group_titles=group_titles,
        group_names=group_names,
        group_consts=group_consts,
        group_order=tuple(group_order),
        declared_ini_entries=tuple(declared_ini_entries),
        declared_levels_by_group=declared_levels_by_group,
        ini_declaration_order=ini_declaration_order,
        ini_declared_casing=ini_declared_casing,
    )


def is_extension_in_sync(catalog: SchemaCatalog) -> bool:
    """
    Verify that compiled C++ `DelimiterGroup` tables match the parsed `schema.hpp`.

    Parameters
    ----------
    catalog : SchemaCatalog
        Schema catalog parsed from `include/ini/schema.hpp`.

    Returns
    -------
    bool
        True if built-in C++ extension tables match `catalog` across all groups and levels.
    """
    if DelimiterGroup.builtin_count() != len(catalog.group_order):
        return False
    for grp_idx in range(len(catalog.group_order)):
        compiled_grp = DelimiterGroup.from_builtin(grp_idx)
        declared_levels = catalog.declared_levels_by_group.get(grp_idx, ())
        if len(compiled_grp) != len(declared_levels):
            return False
        if compiled_grp.name and compiled_grp.name != catalog.group_names.get(grp_idx):
            return False
        for lvl_idx, declared_entries in enumerate(declared_levels):
            compiled_keys = {
                _normalize_lookup_key(raw) for raw in compiled_grp[lvl_idx]
            }
            declared_keys = {entry.lookup_key for entry in declared_entries}
            if compiled_keys != declared_keys:
                return False
            if compiled_grp.is_optional_level(lvl_idx) != any(
                entry.is_optional for entry in declared_entries
            ):
                return False
    return True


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
        "    python tools/ini_schema_analyzer.py evaluate <corpus_dir> --schema <this_file.py>",
        '"""',
        "",
        "SCHEMA_GROUPS: dict[str, list[list[str]]] = {",
    ]

    for grp in groups:
        if grp.header_comment:
            lines.append(f"    # Group {grp.group_idx}: {grp.header_comment}")
        else:
            lines.append(f"    # Group {grp.group_idx}")
        lines.append(f"    {json.dumps(grp.export_key)}: [")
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
            lines.append(
                f"    {json.dumps(grp.export_key)}: {list(grp.optional_levels)},"
            )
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
