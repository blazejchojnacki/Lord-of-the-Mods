"""
@file tools/delimiter_usage_report.py
@brief Standalone diagnostic tool to report delimiter usage and header arity across .ini, .inc, and .str files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lotm.ini import (
    SUPPORTED_EXTENSIONS,
    ConstructFile,
    ConstructLevel,
    DelimiterGroup,
    IniParseError,
    RootItem,
    StrDocument,
    StrEntry,
    parse_ini,
    parse_str,
)

_WS_RE = re.compile(r"\s+")
_EQUALS_TOKEN_RE = re.compile(r"\s*=\s*")
_LEADING_EQUALS_RE = re.compile(r"^=\s*(.+)$")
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
_GROUP_NAMES_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+std::array<std::string_view,\s*INI_DELIMITER_GROUP_COUNT>\s+"
    r"INI_DELIMITER_GROUP_NAMES\s*=\s*\{(.*?)\}\s*;",
    re.DOTALL,
)
_STR_LEVEL_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+STR_DELIMITER_LEVEL\s*=\s*"
    r"(?:compile_static_rules\s*\(\s*)?"
    r"std::to_array<std::string_view>\s*\(\s*\{(.*?)\}\s*\)\s*(?:\)\s*)?;",
    re.DOTALL,
)
_STR_GROUP_NAME_RE = re.compile(
    r'inline\s+constexpr\s+std::string_view\s+STR_DELIMITER_GROUP_NAME\s*=\s*"([^"]+)"\s*;'
)
_QUOTED_STR_RE = re.compile(r'"((?:\\.|[^"\\])*)"')

_ARITY_BUCKETS: tuple[str, ...] = ("0", "1", "2", "3+")
_ARITY_BUCKET_ORDER: dict[str, int] = {
    bucket: idx for idx, bucket in enumerate(_ARITY_BUCKETS)
}


def _find_default_schema_header() -> Path:
    """Locate `include/ini/schema.hpp` by walking up from this script or the current directory."""
    starts = [Path(__file__).resolve().parent, Path.cwd().resolve()]
    for start in starts:
        for parent in (start, *start.parents):
            candidate = parent / "include" / "ini" / "schema.hpp"
            if candidate.is_file():
                return candidate
    return Path("include/ini/schema.hpp")


_DEFAULT_SCHEMA_HEADER = _find_default_schema_header()


@dataclass(frozen=True)
class SchemaLocation:
    """Position of a delimiter in the schema hierarchy (`<GroupName>:L<level>`)."""

    group_idx: int
    level_idx: int
    label: str
    group_title: str = ""
    group_name: str = ""
    group_const: str = ""
    is_optional: bool = False


@dataclass(frozen=True)
class DeclaredDelimiter:
    """Single declared INI/INC delimiter slot parsed from `schema.hpp`."""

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
    """Parsed `ConstructClass`, `StructuredValue`, and `.str` delimiter tables from `schema.hpp`."""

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
    declared_str_entries: tuple[str, ...]
    str_declaration_order: dict[str, int]
    str_declared_casing: dict[str, str]
    str_group_name: str


@dataclass
class VariantStats:
    """
    Usage statistics for a specific (level, has_equals) combination.

    Attributes
    ----------
    count : int
        Total number of times this variant opened a level across scanned files.
    files : list[str]
        Distinct file paths where this variant occurred (capped at 4 entries internally
        so >3 files can be detected while only surfacing up to 3 in reports).
    """

    count: int = 0
    files: list[str] = field(default_factory=list)

    def record(self, file_label: str) -> None:
        """Record a single occurrence in `file_label`."""
        self.count += 1
        if file_label not in self.files and len(self.files) < 4:
            self.files.append(file_label)

    def to_dict(self) -> dict[str, Any]:
        """Serialize variant statistics."""
        exceeds_cap = len(self.files) > 3
        return {
            "count": self.count,
            "distinct_file_cap_exceeded": exceeds_cap,
            "sample_files": [] if exceeds_cap else list(self.files),
        }


@dataclass
class ArityBucketStats:
    """
    Usage statistics for a single block-header argument count bucket (`0`, `1`, `2`, `3+`).

    Attributes
    ----------
    count : int
        Total number of block headers falling into this arity bucket.
    min_args : int | None
        Minimum exact argument count observed in this bucket.
    max_args : int | None
        Maximum exact argument count observed in this bucket.
    files : list[str]
        Distinct file paths where this bucket occurred (capped at 4 entries internally
        so >3 files can be detected while only surfacing up to 3 in reports).
    sample_headers : list[str]
        Up to 3 distinct representative header strings observed in this bucket.
    """

    count: int = 0
    min_args: int | None = None
    max_args: int | None = None
    files: list[str] = field(default_factory=list)
    sample_headers: list[str] = field(default_factory=list)

    def record(self, arg_count: int, file_label: str, sample_header: str) -> None:
        """Record a single block header occurrence for this arity bucket."""
        self.count += 1
        if self.min_args is None or arg_count < self.min_args:
            self.min_args = arg_count
        if self.max_args is None or arg_count > self.max_args:
            self.max_args = arg_count
        if file_label not in self.files and len(self.files) < 4:
            self.files.append(file_label)
        if (
            sample_header
            and sample_header not in self.sample_headers
            and len(self.sample_headers) < 3
        ):
            self.sample_headers.append(sample_header)

    def to_dict(self) -> dict[str, Any]:
        """Serialize arity bucket statistics."""
        exceeds_cap = len(self.files) > 3
        return {
            "count": self.count,
            "min_args": self.min_args,
            "max_args": self.max_args,
            "distinct_file_cap_exceeded": exceeds_cap,
            "sample_files": [] if exceeds_cap else list(self.files),
            "sample_headers": list(self.sample_headers),
        }


@dataclass
class DelimiterStats:
    """
    Aggregated usage and arity statistics for a case-sensitive delimiter in a `(group, level)`.

    Attributes
    ----------
    delimiter : str
        Case-sensitive delimiter string (e.g., ``"Object"``, ``"Draw"``, ``"= FCurve"``).
    source_kind : str
        Source table family (``"INI"`` or ``"STR"``).
    schema_location : SchemaLocation | None
        Matching group and level in the schema hierarchy, if found.
    total_count : int
        Total level-opening occurrences across all variants.
    variants : dict[str, VariantStats]
        Keyed by ``"<level>|<has_equals>"`` where ``has_equals`` is ``"eq"`` or ``"no_eq"``.
    arity_histogram : dict[str, ArityBucketStats]
        Keyed by ``"0"``, ``"1"``, ``"2"``, or ``"3+"`` for INI/INC delimiters; empty for STR.
    """

    delimiter: str
    source_kind: str
    schema_location: SchemaLocation | None = None
    total_count: int = 0
    variants: dict[str, VariantStats] = field(default_factory=dict)
    arity_histogram: dict[str, ArityBucketStats] = field(default_factory=dict)

    def record_hit(
        self,
        level: int,
        has_equals: bool,
        file_label: str,
        schema_loc: SchemaLocation | None = None,
        *,
        arg_count: int | None = None,
        sample_header: str = "",
    ) -> None:
        """Record a level-opening match for a schema level, `=` presence, and optional header arity."""
        if self.schema_location is None and schema_loc is not None:
            self.schema_location = schema_loc
        eq_tag = "eq" if has_equals else "no_eq"
        variant_key = f"{level}|{eq_tag}"
        stats = self.variants.get(variant_key)
        if stats is None:
            stats = VariantStats()
            self.variants[variant_key] = stats
        stats.record(file_label)

        if self.source_kind == "INI" and arg_count is not None:
            bucket_key = _arity_bucket_key(arg_count)
            bucket = self.arity_histogram.get(bucket_key)
            if bucket is None:
                bucket = ArityBucketStats()
                self.arity_histogram[bucket_key] = bucket
            bucket.record(arg_count, file_label, sample_header)

        self.total_count += 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize delimiter usage and arity statistics into a dictionary."""
        formatted_variants: dict[str, dict[str, Any]] = {}
        for key in sorted(
            self.variants.keys(),
            key=lambda k: (int(k.split("|", 1)[0]), k.split("|", 1)[1]),
        ):
            lvl_str, eq_tag = key.split("|", 1)
            lvl_num = int(lvl_str)
            has_equals = eq_tag == "eq"
            entry = self.variants[key].to_dict()
            entry["level"] = f"L{lvl_num}"
            entry["has_equals"] = has_equals
            entry["display_label"] = _format_variant_display(self.delimiter, has_equals)
            formatted_variants[key] = entry

        formatted_arity: dict[str, dict[str, Any]] | None = None
        template_hint: str | None = None
        if self.source_kind == "INI":
            formatted_arity = {
                bucket_key: self.arity_histogram[bucket_key].to_dict()
                for bucket_key in _ARITY_BUCKETS
                if bucket_key in self.arity_histogram
            }
            template_hint = _infer_arity_template(self)

        return {
            "delimiter": self.delimiter,
            "source_kind": self.source_kind,
            "schema_category": (
                self.schema_location.label if self.schema_location else "UNMAPPED"
            ),
            "schema_group": (
                self.schema_location.group_idx if self.schema_location else None
            ),
            "schema_group_name": (
                self.schema_location.group_name if self.schema_location else ""
            ),
            "schema_group_const": (
                self.schema_location.group_const if self.schema_location else ""
            ),
            "schema_group_title": (
                self.schema_location.group_title if self.schema_location else ""
            ),
            "schema_level": (
                self.schema_location.level_idx if self.schema_location else None
            ),
            "is_optional_level": (
                self.schema_location.is_optional if self.schema_location else False
            ),
            "total_count": self.total_count,
            "variants": formatted_variants,
            "arity_histogram": formatted_arity,
            "template_hint": template_hint,
        }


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


def _normalize_lookup_key(raw_delim: str) -> str:
    """Normalize a raw delimiter specification into a case-insensitive lookup key."""
    norm = _normalize_equals_spacing(raw_delim)
    leading = _LEADING_EQUALS_RE.match(norm)
    if leading:
        return f"= {leading.group(1).strip()}".lower()
    return _strip_all_equals_tokens(raw_delim).lower()


def _canonical_declared_base_name(raw_delim: str) -> str:
    """Extract the case-preserved base display name of a declared delimiter from `schema.hpp`."""
    norm = _normalize_equals_spacing(raw_delim)
    leading = _LEADING_EQUALS_RE.match(norm)
    if leading:
        return f"= {leading.group(1).strip()}"
    return _strip_all_equals_tokens(raw_delim)


def _arity_bucket_key(arg_count: int) -> str:
    """Map a non-negative header argument count into `'0'`, `'1'`, `'2'`, or `'3+'`."""
    if arg_count <= 0:
        return "0"
    if arg_count == 1:
        return "1"
    if arg_count == 2:
        return "2"
    return "3+"


def _count_header_args(block: ConstructLevel, *, is_structured_value: bool) -> int:
    """Count trailing block-header argument tokens for arity histogram bucketing."""
    if is_structured_value:
        return len(block.identifier.split())
    return len(block.name.split()) + len(block.identifier.split())


def _format_sample_header(block: ConstructLevel, *, max_len: int = 120) -> str:
    """Build a compact single-line representation of a block header for report samples."""
    parts = [
        _collapse_ws(part)
        for part in (block._class, block.name, block.identifier)
        if part.strip()
    ]
    header = " ".join(parts)
    if len(header) > max_len:
        return header[: max_len - 3].rstrip() + "..."
    return header


def _infer_arity_template(stat: DelimiterStats) -> str | None:
    """Derive a concise empirical arity template hint from observed `=` usage and arity buckets."""
    if stat.source_kind != "INI" or not stat.arity_histogram:
        return None

    eq_count = sum(
        v.count for k, v in stat.variants.items() if k.endswith("|eq")
    )
    no_eq_count = sum(
        v.count for k, v in stat.variants.items() if k.endswith("|no_eq")
    )

    is_sv = stat.delimiter.startswith("= ")
    if is_sv:
        rhs_kw = stat.delimiter[2:]
        if eq_count > 0 and no_eq_count > 0:
            prefix = f"<key> [=] {rhs_kw}"
        elif eq_count > 0:
            prefix = f"<key> = {rhs_kw}"
        else:
            prefix = f"<key> {rhs_kw}"
    else:
        if eq_count > 0 and no_eq_count > 0:
            prefix = f"{stat.delimiter} [=]"
        elif eq_count > 0:
            prefix = f"{stat.delimiter} ="
        else:
            prefix = stat.delimiter

    bucket_ranks = sorted(
        _ARITY_BUCKET_ORDER[b]
        for b in stat.arity_histogram
        if b in _ARITY_BUCKET_ORDER
    )
    if not bucket_ranks:
        return prefix

    min_r = bucket_ranks[0]
    max_r = bucket_ranks[-1]

    if is_sv:
        sv_suffixes: dict[tuple[int, int], str] = {
            (0, 0): "",
            (1, 1): " <id>",
            (2, 2): " <id> <arg2>",
            (3, 3): " <id> <arg2> <arg3...>",
            (0, 1): " [<id>]",
            (0, 2): " [<id> [<arg2>]]",
            (0, 3): " [<id> ...]",
            (1, 2): " <id> [<arg2>]",
            (1, 3): " <id> [<arg2> ...]",
            (2, 3): " <id> <arg2> [<arg3...>]",
        }
        return f"{prefix}{sv_suffixes[(min_r, max_r)]}"

    cc_suffixes: dict[tuple[int, int], str] = {
        (0, 0): "",
        (1, 1): " <name>",
        (2, 2): " <name> <id>",
        (3, 3): " <name> <id> <arg3...>",
        (0, 1): " [<name>]",
        (0, 2): " [<name> [<id>]]",
        (0, 3): " [<name> [<id> ...]]",
        (1, 2): " <name> [<id>]",
        (1, 3): " <name> [<id> ...]",
        (2, 3): " <name> <id> [<arg3...>]",
    }
    return f"{prefix}{cc_suffixes[(min_r, max_r)]}"


def _strip_line_comments_outside_quotes(text: str) -> str:
    """Remove `//` comments outside string literals so commented-out entries are ignored."""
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
            desc = (cmt_match.group(1) or cmt_match.group(2) or "").strip()
            pending_desc = desc
            continue
        decl_match = _GROUP_L0_DECL_RE.search(stripped)
        if decl_match:
            group_name = decl_match.group(1)
            if pending_desc is not None:
                descriptions[group_name] = pending_desc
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
            q_match.group(1).encode("utf-8").decode("unicode_escape")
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


def _build_schema_catalog_from_header(
    schema_header: Path = _DEFAULT_SCHEMA_HEADER,
) -> SchemaCatalog:
    """
    Build lookup tables mapping active `G_<NAME>_L<l>` (and legacy `G<g>_L<l>`)
    `ConstructClass`, `StructuredValue`, and `.str` delimiters from `schema.hpp`
    (or sibling `schema_tables.hpp`) in `BUILTIN_INI_DELIMITER_GROUPS` runtime order.
    """
    header_path = Path(schema_header)
    if not header_path.is_file():
        header_path = _find_default_schema_header()
    if not header_path.is_file():
        raise FileNotFoundError(
            f"schema.hpp not found at '{schema_header}'. Pass --schema-header with the valid path."
        )

    raw_hpp = header_path.read_text(encoding="utf-8", errors="replace")
    cleaned_hpp = _strip_line_comments_outside_quotes(raw_hpp)

    if not _GROUP_LEVEL_ARRAY_RE.search(cleaned_hpp):
        sibling_tables = header_path.with_name("schema_tables.hpp")
        if sibling_tables.is_file():
            raw_hpp = sibling_tables.read_text(encoding="utf-8", errors="replace")
            cleaned_hpp = _strip_line_comments_outside_quotes(raw_hpp)

    group_descriptions = _extract_group_descriptions(raw_hpp)
    optional_pairs = {
        (m.group(1), int(m.group(2))) for m in _OPTIONAL_LEVEL_RE.finditer(cleaned_hpp)
    }

    levels_by_const: dict[str, dict[int, list[str]]] = {}
    declared_const_order: list[str] = []
    for match in _GROUP_LEVEL_ARRAY_RE.finditer(cleaned_hpp):
        grp_const = match.group(1)
        lvl_idx = int(match.group(2))
        body = match.group(3)
        if grp_const not in levels_by_const:
            levels_by_const[grp_const] = {}
            declared_const_order.append(grp_const)
        tokens = [
            q_match.group(1).encode("utf-8").decode("unicode_escape")
            for q_match in _QUOTED_STR_RE.finditer(body)
        ]
        levels_by_const[grp_const][lvl_idx] = tokens

    group_order = _extract_group_order(cleaned_hpp, declared_const_order)
    for grp_const in declared_const_order:
        if grp_const not in group_order:
            group_order.append(grp_const)

    resolved_group_names = _extract_group_names(cleaned_hpp, group_order)

    group_titles: dict[int, str] = {}
    group_names: dict[int, str] = {}
    group_consts: dict[int, str] = {}
    class_lookup: dict[str, list[SchemaLocation]] = defaultdict(list)
    sv_locs: dict[str, list[SchemaLocation]] = defaultdict(list)
    sv_canonical: dict[str, str] = {}
    declared_ini_entries: list[DeclaredDelimiter] = []
    declared_levels_by_group: dict[int, tuple[tuple[DeclaredDelimiter, ...], ...]] = {}
    ini_declaration_order: dict[tuple[int, int, str], int] = {}
    ini_declared_casing: dict[tuple[int, int, str], str] = {}

    for group_idx, grp_const in enumerate(group_order):
        grp_name = resolved_group_names[group_idx]
        desc = group_descriptions.get(grp_const, "")
        title = _format_group_title(group_idx, grp_name, desc)
        group_titles[group_idx] = title
        group_names[group_idx] = grp_name
        group_consts[group_idx] = grp_const

        lvl_dict = levels_by_const.get(grp_const, {})
        max_lvl = max(lvl_dict.keys()) if lvl_dict else -1
        group_level_tuples: list[tuple[DeclaredDelimiter, ...]] = []

        for level_idx in range(max_lvl + 1):
            is_opt = (grp_const, level_idx) in optional_pairs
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
            for decl_idx, raw_token in enumerate(lvl_dict.get(level_idx, [])):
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

                norm_token = _normalize_equals_spacing(raw_token)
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

    declared_str_entries: list[str] = []
    str_declaration_order: dict[str, int] = {}
    str_declared_casing: dict[str, str] = {}
    str_match = _STR_LEVEL_ARRAY_RE.search(cleaned_hpp)
    if str_match:
        declared_str_entries = [
            q_match.group(1).encode("utf-8").decode("unicode_escape")
            for q_match in _QUOTED_STR_RE.finditer(str_match.group(1))
        ]
        for idx, raw_str in enumerate(declared_str_entries):
            str_declaration_order.setdefault(raw_str.lower(), idx)
            str_declared_casing.setdefault(raw_str.lower(), raw_str)

    str_name_match = _STR_GROUP_NAME_RE.search(cleaned_hpp)
    str_group_name = (
        str_name_match.group(1)
        if str_name_match
        else (DelimiterGroup.from_str_schema().name or "StrSchema")
    )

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
        declared_str_entries=tuple(declared_str_entries),
        str_declaration_order=str_declaration_order,
        str_declared_casing=str_declared_casing,
        str_group_name=str_group_name,
    )


def _is_extension_in_sync(catalog: SchemaCatalog) -> bool:
    """Verify that compiled C++ `DelimiterGroup` tables match the parsed `schema.hpp`."""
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


def _pick_preferred_location(
    candidates: list[SchemaLocation] | None,
    schema_level: int,
    preferred_group_idx: int | None = None,
) -> SchemaLocation | None:
    """Return the closest `SchemaLocation` matching `(preferred_group_idx, schema_level)`."""
    if not candidates:
        return None
    if preferred_group_idx is not None:
        for loc in candidates:
            if loc.group_idx == preferred_group_idx and loc.level_idx == schema_level:
                return loc
    for loc in candidates:
        if loc.level_idx == schema_level:
            return loc
    return candidates[0]


def _extract_class_delimiter_and_equals(block: ConstructLevel) -> tuple[str, bool]:
    """Extract the case-preserved `ConstructClass` delimiter name and `=` presence."""
    raw_text = (
        block._class.strip() if block._class.strip() else block.canonical_class.strip()
    )
    norm = _normalize_equals_spacing(raw_text)
    if not norm:
        return "", False

    parts = norm.split(" ")
    had_trailing_eq = len(parts) >= 2 and parts[-1] == "="
    while parts and parts[-1] == "=":
        parts.pop()
    base_delim = " ".join(parts).strip() or norm

    has_equals = (not block.missing_equals) and had_trailing_eq
    return base_delim, has_equals


def _match_block_in_group_with_fallthrough(
    block: ConstructLevel,
    group: DelimiterGroup,
    start_schema_idx: int,
) -> int | None:
    """Match a parsed `ConstructLevel` against `group` starting at `start_schema_idx` with optional fallthrough."""
    base_delim, _ = _extract_class_delimiter_and_equals(block)
    class_key_ci = _strip_all_equals_tokens(base_delim).lower()
    sv_key_ci = _collapse_ws(block.name).lower()

    idx = start_schema_idx
    group_len = len(group)
    while idx < group_len:
        level_raws = group[idx]
        for raw_delim in level_raws:
            norm = _normalize_equals_spacing(raw_delim)
            if _LEADING_EQUALS_RE.match(norm):
                continue
            if class_key_ci and _strip_all_equals_tokens(norm).lower() == class_key_ci:
                return idx
        if sv_key_ci:
            for raw_delim in level_raws:
                norm = _normalize_equals_spacing(raw_delim)
                leading = _LEADING_EQUALS_RE.match(norm)
                if leading and leading.group(1).strip().lower() == sv_key_ci:
                    return idx
        if not group.is_optional_level(idx):
            break
        idx += 1
    return None


def _canonical_delimiter_and_equals(
    block: ConstructLevel,
    catalog: SchemaCatalog,
    schema_level: int,
    preferred_group_idx: int | None = None,
) -> tuple[str, bool, SchemaLocation | None, bool]:
    """
    Return `(case_sensitive_delimiter, has_equals, matched_schema_loc, is_structured_value)`.

    Evaluates `ConstructClass` before `StructuredValue` within `(preferred_group_idx, schema_level)`
    first, matching C++ `match_delimiter_rule()` precedence without cross-group leakage.
    """
    base_delim, class_has_equals = _extract_class_delimiter_and_equals(block)
    if not base_delim:
        return "", False, None, False

    class_lookup_key = _strip_all_equals_tokens(base_delim).lower()
    class_candidates = catalog.class_lookup.get(class_lookup_key)
    sv_key = _collapse_ws(block.name).lower()
    sv_entry = catalog.structured_value_lookup.get(sv_key) if sv_key else None

    if preferred_group_idx is not None:
        if class_candidates:
            for loc in class_candidates:
                if (
                    loc.group_idx == preferred_group_idx
                    and loc.level_idx == schema_level
                ):
                    return base_delim, class_has_equals, loc, False
        if sv_entry is not None:
            sv_display, sv_candidates = sv_entry
            for loc in sv_candidates:
                if (
                    loc.group_idx == preferred_group_idx
                    and loc.level_idx == schema_level
                ):
                    return sv_display, (not block.missing_equals), loc, True

    if class_candidates:
        for loc in class_candidates:
            if loc.level_idx == schema_level:
                return base_delim, class_has_equals, loc, False

    if sv_entry is not None:
        sv_display, sv_candidates = sv_entry
        sv_loc = _pick_preferred_location(
            sv_candidates, schema_level, preferred_group_idx
        )
        return sv_display, (not block.missing_equals), sv_loc, True

    fallback_loc = _pick_preferred_location(
        class_candidates, schema_level, preferred_group_idx
    )
    return base_delim, class_has_equals, fallback_loc, False


def _format_variant_display(delimiter: str, has_equals: bool) -> str:
    """Format a delimiter variant for human-readable output (e.g. `'Draw ='` or `'= FCurve'`)."""
    if delimiter.startswith("= "):
        return delimiter if has_equals else f"{delimiter} (no =)"
    if has_equals:
        return f"{delimiter} ="
    return delimiter


def _resolve_fallback_location(
    doc: ConstructFile,
    case_sensitive_delim: str,
    schema_level: int,
    catalog: SchemaCatalog,
    preferred_group: DelimiterGroup | None = None,
) -> SchemaLocation | None:
    """Resolve a `SchemaLocation` from `doc.delimiters` (`DelimiterGroup.name`) when unmapped in `schema.hpp`."""
    target_ci = _normalize_lookup_key(case_sensitive_delim)
    if not target_ci:
        return None

    ordered_groups: list[DelimiterGroup] = []
    if preferred_group is not None:
        ordered_groups.append(preferred_group)
    for grp in doc.delimiters:
        if grp is not preferred_group:
            ordered_groups.append(grp)

    first_match: SchemaLocation | None = None
    for group in ordered_groups:
        schema_idx = group.schema_index
        grp_idx = schema_idx if schema_idx is not None else 9_998
        grp_name = (
            group.name
            or (
                catalog.group_names.get(schema_idx, f"Group{schema_idx}")
                if schema_idx is not None
                else "Unmapped"
            )
        )
        grp_const = (
            catalog.group_consts.get(schema_idx, "") if schema_idx is not None else ""
        )
        grp_title = (
            catalog.group_titles.get(schema_idx, f"Group {schema_idx} — {grp_name}")
            if schema_idx is not None
            else f"Group — {grp_name}"
        )
        for lvl_idx, level_items in enumerate(group):
            for raw_delim in level_items:
                if _normalize_lookup_key(raw_delim) == target_ci:
                    loc = SchemaLocation(
                        group_idx=grp_idx,
                        level_idx=lvl_idx,
                        label=f"{grp_name}:L{lvl_idx}",
                        group_title=grp_title,
                        group_name=grp_name,
                        group_const=grp_const,
                        is_optional=group.is_optional_level(lvl_idx),
                    )
                    if lvl_idx == schema_level:
                        return loc
                    if first_match is None:
                        first_match = loc
    return first_match


def _collect_ini_or_inc_hits(
    doc: ConstructFile,
    file_label: str,
    catalog: SchemaCatalog,
    stats_map: dict[tuple[str, int, int, str], DelimiterStats],
    used_ini_slots: set[tuple[int, int, str]],
    file_errors: list[str],
) -> None:
    """Walk a parsed `.ini` or `.inc` AST recording per-`(group, level, delimiter)` stats and arity."""
    file_errors.extend(doc.errors)

    base_level = max(0, doc.start_level)
    doc_groups = list(doc.delimiters)

    def _resolve_top_level_group(
        block: ConstructLevel,
        current_group: DelimiterGroup | None,
    ) -> tuple[DelimiterGroup | None, int]:
        if current_group is not None:
            start_idx = current_group.first_schema_index_for_depth(base_level)
            matched = _match_block_in_group_with_fallthrough(
                block, current_group, start_idx
            )
            if matched is not None:
                return current_group, matched

        for candidate in doc_groups:
            if candidate is current_group:
                continue
            start_idx = candidate.first_schema_index_for_depth(base_level)
            matched = _match_block_in_group_with_fallthrough(
                block, candidate, start_idx
            )
            if matched is not None:
                return candidate, matched

        return current_group, base_level

    def _walk(
        items: Sequence[RootItem],
        active_group: DelimiterGroup | None,
        schema_idx: int,
        is_root: bool,
    ) -> None:
        current_group = active_group
        for item in items:
            if not isinstance(item, ConstructLevel):
                continue

            if is_root:
                block_group, matched_schema_idx = _resolve_top_level_group(
                    item, current_group
                )
                current_group = block_group
            else:
                block_group = current_group
                if block_group is not None:
                    matched = _match_block_in_group_with_fallthrough(
                        item, block_group, schema_idx
                    )
                    matched_schema_idx = matched if matched is not None else schema_idx
                else:
                    matched_schema_idx = schema_idx

            preferred_grp_idx = (
                block_group.schema_index if block_group is not None else None
            )
            delim_name, has_equals, resolved_loc, is_sv = (
                _canonical_delimiter_and_equals(
                    item, catalog, matched_schema_idx, preferred_grp_idx
                )
            )
            if not delim_name:
                continue

            loc = resolved_loc or _resolve_fallback_location(
                doc, delim_name, matched_schema_idx, catalog, block_group
            )

            lookup_key = _normalize_lookup_key(delim_name)
            if preferred_grp_idx is not None:
                used_ini_slots.add((preferred_grp_idx, matched_schema_idx, lookup_key))
            elif loc is not None:
                used_ini_slots.add((loc.group_idx, loc.level_idx, lookup_key))

            stat_group_idx = (
                loc.group_idx
                if loc is not None
                else (preferred_grp_idx if preferred_grp_idx is not None else 9_999)
            )
            stat_level_idx = loc.level_idx if loc is not None else matched_schema_idx
            key = ("INI", stat_group_idx, stat_level_idx, delim_name)
            stat = stats_map.get(key)
            if stat is None:
                stat = DelimiterStats(
                    delimiter=delim_name,
                    source_kind="INI",
                    schema_location=loc,
                )
                stats_map[key] = stat

            arg_count = _count_header_args(item, is_structured_value=is_sv)
            sample_header = _format_sample_header(item)
            stat.record_hit(
                level=stat_level_idx,
                has_equals=has_equals,
                file_label=file_label,
                schema_loc=loc,
                arg_count=arg_count,
                sample_header=sample_header,
            )

            _walk(item.items, block_group, matched_schema_idx + 1, is_root=False)

    initial_group = doc_groups[0] if doc_groups else None
    initial_schema_idx = (
        initial_group.first_schema_index_for_depth(base_level)
        if initial_group is not None
        else base_level
    )
    _walk(doc.items, initial_group, initial_schema_idx, is_root=True)


def _collect_str_hits(
    doc: StrDocument,
    file_label: str,
    catalog: SchemaCatalog,
    stats_map: dict[tuple[str, int, int, str], DelimiterStats],
    used_str_keys: set[str],
    file_errors: list[str],
) -> None:
    """Collect `.str` localization category delimiters (`StrEntry.category`, without arity)."""
    file_errors.extend(doc.errors)
    str_name = catalog.str_group_name

    for entry in doc.entries:
        if not isinstance(entry, StrEntry):
            continue
        category = _collapse_ws(entry.category)
        if not category:
            continue

        parts = category.split(" ")
        had_trailing_eq = len(parts) >= 2 and parts[-1] == "="
        while parts and parts[-1] == "=":
            parts.pop()
        delim_name = " ".join(parts).strip() or category
        used_str_keys.add(delim_name.lower())

        key = ("STR", 10_000, 0, delim_name)
        stat = stats_map.get(key)
        if stat is None:
            stat = DelimiterStats(
                delimiter=delim_name,
                source_kind="STR",
                schema_location=SchemaLocation(
                    group_idx=10_000,
                    level_idx=0,
                    label=str_name,
                    group_title=str_name,
                    group_name=str_name,
                ),
            )
            stats_map[key] = stat

        stat.record_hit(
            level=0,
            has_equals=had_trailing_eq,
            file_label=file_label,
        )


def _iter_target_files(corpus_dir: Path, recursive: bool) -> list[Path]:
    """Return sorted `.ini`, `.inc`, and `.str` files under `corpus_dir`."""
    iterator = corpus_dir.rglob("*") if recursive else corpus_dir.glob("*")
    matched: list[Path] = []
    for path in iterator:
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS:
            matched.append(path)
    matched.sort(key=lambda p: str(p).lower())
    return matched


def _delimiter_sort_key(
    stat: DelimiterStats,
    catalog: SchemaCatalog,
) -> tuple[int, int, int, int, str, str]:
    """Sort by schema group, level, `schema.hpp` declaration order, canonical casing, then name."""
    if stat.source_kind == "STR":
        lower_delim = stat.delimiter.lower()
        str_idx = catalog.str_declaration_order.get(lower_delim, 9_999_999)
        exact_case = (
            0 if stat.delimiter == catalog.str_declared_casing.get(lower_delim) else 1
        )
        return (10_000, 0, str_idx, exact_case, stat.delimiter, stat.source_kind)

    if stat.schema_location is not None:
        grp_idx = stat.schema_location.group_idx
        lvl_idx = stat.schema_location.level_idx
        slot_key = (grp_idx, lvl_idx, _normalize_lookup_key(stat.delimiter))
        decl_idx = catalog.ini_declaration_order.get(slot_key, 9_999_999)
        exact_case = (
            0 if stat.delimiter == catalog.ini_declared_casing.get(slot_key) else 1
        )
        return (grp_idx, lvl_idx, decl_idx, exact_case, stat.delimiter, stat.source_kind)

    return (9_999, 9_999, 9_999_999, 1, stat.delimiter, stat.source_kind)


def analyze_corpus(
    corpus_dir: str | os.PathLike[str],
    *,
    recursive: bool = True,
    schema_header: str | os.PathLike[str] = _DEFAULT_SCHEMA_HEADER,
) -> dict[str, Any]:
    """
    Analyze delimiter usage and block-header arity across `.ini`, `.inc`, and `.str` files.

    Parameters
    ----------
    corpus_dir : str | os.PathLike[str]
        Directory containing `.ini`, `.inc`, and/or `.str` files to inspect.
    recursive : bool, default=True
        Whether to search subdirectories recursively.
    schema_header : str | os.PathLike[str], default=_DEFAULT_SCHEMA_HEADER
        Path to `schema.hpp` used to map delimiters and compute unused schema entries.

    Returns
    -------
    dict[str, Any]
        Structured diagnostic payload ready for report rendering.

    Raises
    ------
    FileNotFoundError
        If `corpus_dir` or `schema_header` does not exist.

    Examples
    --------
    >>> import tempfile
    >>> from pathlib import Path
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     p = Path(tmp) / "sample.ini"
    ...     _ = p.write_text("Weapon TestSword\\n  Damage = 10\\nEnd\\n", encoding="utf-8")
    ...     data = analyze_corpus(tmp)
    ...     data["summary"]["files_scanned"]
    1
    """
    root = Path(corpus_dir)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {root}")

    files = _iter_target_files(root, recursive=recursive)
    catalog = _build_schema_catalog_from_header(Path(schema_header))
    extension_in_sync = _is_extension_in_sync(catalog)
    stats_map: dict[tuple[str, int, int, str], DelimiterStats] = {}
    used_ini_slots: set[tuple[int, int, str]] = set()
    used_str_keys: set[str] = set()
    file_records: list[dict[str, Any]] = []
    ext_counts: dict[str, int] = defaultdict(int)

    for file_path in files:
        ext = file_path.suffix.lower()
        ext_counts[ext] += 1
        file_label = file_path.relative_to(root).as_posix()
        file_errors: list[str] = []
        recognized_start_level: int | None = None

        try:
            if ext == ".str":
                str_doc = parse_str(file_path, strict=False)
                _collect_str_hits(
                    str_doc, file_label, catalog, stats_map, used_str_keys, file_errors
                )
                recognized_start_level = 0
            else:
                ini_doc = parse_ini(file_path, strict=False)
                recognized_start_level = ini_doc.start_level
                _collect_ini_or_inc_hits(
                    ini_doc,
                    file_label,
                    catalog,
                    stats_map,
                    used_ini_slots,
                    file_errors,
                )
        except IniParseError as exc:
            file_errors.append(str(exc))

        file_records.append(
            {
                "file": file_label,
                "extension": ext,
                "start_level": recognized_start_level,
                "errors": file_errors,
            }
        )

    ini_scanned = ext_counts.get(".ini", 0) + ext_counts.get(".inc", 0) > 0
    str_scanned = ext_counts.get(".str", 0) > 0

    unused_ini: list[dict[str, Any]] | None = None
    if ini_scanned:
        unused_ini = [
            {
                "delimiter": decl.raw,
                "schema_group": decl.group_idx,
                "schema_group_name": decl.group_name,
                "schema_group_const": decl.group_const,
                "schema_group_title": decl.group_title,
                "schema_level": decl.level_idx,
                "schema_category": f"{decl.group_name}:L{decl.level_idx}",
                "is_optional_level": decl.is_optional,
            }
            for decl in catalog.declared_ini_entries
            if (decl.group_idx, decl.level_idx, decl.lookup_key) not in used_ini_slots
        ]

    unused_str: list[str] | None = None
    if str_scanned:
        unused_str = [
            raw
            for raw in catalog.declared_str_entries
            if raw.lower() not in used_str_keys
        ]

    sorted_delims = sorted(
        stats_map.values(),
        key=lambda stat: _delimiter_sort_key(stat, catalog),
    )

    return {
        "corpus_dir": str(root.resolve()),
        "recursive": recursive,
        "summary": {
            "files_scanned": len(files),
            "by_extension": dict(sorted(ext_counts.items())),
            "unique_delimiters": len(sorted_delims),
            "files_with_errors": sum(1 for r in file_records if r["errors"]),
            "unused_ini_delimiters": (
                len(unused_ini) if unused_ini is not None else None
            ),
            "unused_str_delimiters": (
                len(unused_str) if unused_str is not None else None
            ),
            "schema_extension_mismatch": not extension_in_sync,
        },
        "unused_delimiters": {
            "ini": unused_ini,
            "str": unused_str,
        },
        "delimiters": [d.to_dict() for d in sorted_delims],
        "files": file_records,
    }


def _escape_inline_code(text: str) -> str:
    """Make text safe for single-backtick Markdown inline code spans."""
    return text.replace("`", "'")


def _escape_md_cell(text: str) -> str:
    """Escape pipe characters and backticks for Markdown table cells."""
    return _escape_inline_code(text).replace("|", "\\|")


def _format_file_note(entry: dict[str, Any]) -> str:
    """Format distinct sample file references with the `>3 files` cap."""
    if entry.get("distinct_file_cap_exceeded", False):
        return ">3 files"
    sample_files = entry.get("sample_files", [])
    if sample_files:
        return ", ".join(f"`{_escape_inline_code(str(f))}`" for f in sample_files)
    return "none"


def render_readable_report(report_data: dict[str, Any]) -> str:
    """
    Render a human-readable Markdown report grouped by schema group and level in `schema.hpp` order,
    including unused schema delimiters, an INI/INC arity template summary table, and per-delimiter
    variant and arity histograms.

    Parameters
    ----------
    report_data : dict[str, Any]
        Diagnostic dictionary returned by `analyze_corpus`.

    Returns
    -------
    str
        Formatted Markdown diagnostic report.

    Examples
    --------
    >>> text = render_readable_report({
    ...     "corpus_dir": "/tmp/mod",
    ...     "summary": {
    ...         "files_scanned": 1,
    ...         "by_extension": {".ini": 1},
    ...         "unique_delimiters": 1,
    ...         "files_with_errors": 0,
    ...         "unused_ini_delimiters": 0,
    ...         "unused_str_delimiters": None,
    ...         "schema_extension_mismatch": False,
    ...     },
    ...     "unused_delimiters": {"ini": [], "str": None},
    ...     "delimiters": [{
    ...         "delimiter": "Draw",
    ...         "source_kind": "INI",
    ...         "schema_category": "Object:L2",
    ...         "schema_group": 1,
    ...         "schema_group_name": "Object",
    ...         "schema_group_const": "G_OBJECT",
    ...         "schema_group_title": "Group 1 — Object",
    ...         "schema_level": 2,
    ...         "is_optional_level": False,
    ...         "total_count": 1,
    ...         "variants": {
    ...             "2|eq": {
    ...                 "count": 1,
    ...                 "distinct_file_cap_exceeded": False,
    ...                 "sample_files": ["aotrbalroglair.ini"],
    ...                 "level": "L2",
    ...                 "has_equals": True,
    ...                 "display_label": "Draw =",
    ...             }
    ...         },
    ...         "arity_histogram": {
    ...             "2": {
    ...                 "count": 1,
    ...                 "min_args": 2,
    ...                 "max_args": 2,
    ...                 "distinct_file_cap_exceeded": False,
    ...                 "sample_files": ["aotrbalroglair.ini"],
    ...                 "sample_headers": ["Draw = W3DScriptedModelDraw ModuleTag_01"],
    ...             }
    ...         },
    ...         "template_hint": "Draw = <name> <id>",
    ...     }],
    ...     "files": [],
    ... })
    >>> "### Group 1 — Object" in text
    True
    >>> "Draw = <name> <id>" in text
    True
    """
    summary = report_data.get("summary", {})
    lines: list[str] = [
        "## Delimiter Usage Report",
        "",
        f"- **Corpus:** `{report_data.get('corpus_dir', '')}`",
        f"- **Files Scanned:** {summary.get('files_scanned', 0)}",
        f"- **By Extension:** `{json.dumps(summary.get('by_extension', {}), sort_keys=True)}`",
        f"- **Unique Delimiter Entries Observed (per group/level/case):** {summary.get('unique_delimiters', 0)}",
        f"- **Files With Parser Errors:** {summary.get('files_with_errors', 0)}",
    ]

    if summary.get("unused_ini_delimiters") is not None:
        lines.append(
            f"- **Unused INI/INC Schema Delimiters:** {summary['unused_ini_delimiters']}"
        )
    if summary.get("unused_str_delimiters") is not None:
        lines.append(
            f"- **Unused STR Schema Delimiters:** {summary['unused_str_delimiters']}"
        )
    if summary.get("schema_extension_mismatch"):
        lines.append(
            "- **Warning:** Compiled `lotm._core` extension tables differ from `schema.hpp`. "
            "Rebuild/reinstall the Python package (`pip install --no-build-isolation --no-deps -e .`) "
            "so parsing uses the updated header."
        )
    lines.append("")

    unused_data = report_data.get("unused_delimiters", {})
    unused_ini = unused_data.get("ini")
    unused_str = unused_data.get("str")

    lines.append("### Unused Schema Delimiters")
    lines.append("")
    if unused_ini is None and unused_str is None:
        lines.append("_No `.ini`, `.inc`, or `.str` files were scanned._")
        lines.append("")
    else:
        if unused_ini is not None:
            if not unused_ini:
                lines.append(
                    "All declared INI/INC schema delimiters were used at least once."
                )
                lines.append("")
            else:
                lines.append(f"#### INI/INC ({len(unused_ini)} unused)")
                grouped_unused: dict[tuple[int, str, int, bool], list[str]] = (
                    defaultdict(list)
                )
                for entry in unused_ini:
                    g_key = (
                        int(entry["schema_group"]),
                        str(entry["schema_group_title"]),
                        int(entry["schema_level"]),
                        bool(entry.get("is_optional_level", False)),
                    )
                    grouped_unused[g_key].append(str(entry["delimiter"]))
                for (_grp_idx, grp_title, lvl_idx, is_opt), delim_list in sorted(
                    grouped_unused.items()
                ):
                    opt_tag = " [optional]" if is_opt else ""
                    formatted = ", ".join(
                        f"`{_escape_inline_code(d)}`" for d in delim_list
                    )
                    lines.append(
                        f"- **{grp_title}** — `L{lvl_idx}`{opt_tag}: {formatted}"
                    )
                lines.append("")
        else:
            lines.append(
                "_No `.ini` or `.inc` files were scanned; INI/INC delimiter usage was not evaluated._"
            )
            lines.append("")

        if unused_str is not None:
            if not unused_str:
                lines.append(
                    "All declared STR schema delimiters were used at least once."
                )
                lines.append("")
            else:
                lines.append(f"#### STR ({len(unused_str)} unused)")
                lines.append(
                    "- "
                    + ", ".join(f"`{_escape_inline_code(d)}`" for d in unused_str)
                )
                lines.append("")
        else:
            lines.append(
                "_No `.str` files were scanned; STR delimiter usage was not evaluated._"
            )
            lines.append("")

    delimiters = report_data.get("delimiters", [])
    ini_delims_with_arity = [
        d
        for d in delimiters
        if d.get("source_kind") == "INI" and d.get("arity_histogram")
    ]
    if ini_delims_with_arity:
        lines.append("### Arity Template Summary (INI/INC)")
        lines.append("")
        lines.append(
            "| Group | Level | Delimiter | Total | 0 | 1 | 2 | 3+ | Template Hint |"
        )
        lines.append("|---|---|---|---:|---:|---:|---:|---:|---|")
        for delim_entry in ini_delims_with_arity:
            grp_label = str(
                delim_entry.get("schema_group_name") or "Unmapped"
            )
            lvl_val = delim_entry.get("schema_level")
            lvl_col = f"L{lvl_val}" if lvl_val is not None else "-"
            if delim_entry.get("is_optional_level"):
                lvl_col += " (opt)"
            delim_col = _escape_md_cell(str(delim_entry["delimiter"]))
            total = int(delim_entry["total_count"])
            hist = delim_entry.get("arity_histogram") or {}
            counts = [int(hist.get(b, {}).get("count", 0)) for b in _ARITY_BUCKETS]
            hint = delim_entry.get("template_hint") or ""
            hint_col = f"`{_escape_md_cell(str(hint))}`" if hint else "-"
            lines.append(
                f"| `{_escape_md_cell(grp_label)}` | `{lvl_col}` | `{delim_col}` "
                f"| {total} | {counts[0]} | {counts[1]} | {counts[2]} | {counts[3]} "
                f"| {hint_col} |"
            )
        lines.append("")

    lines.append("---")
    lines.append("")

    if not delimiters:
        lines.append("_No delimiter level openings recorded._")
        return "\n".join(lines) + "\n"

    current_group_heading: str | None = None

    for delim_entry in delimiters:
        group_idx = delim_entry.get("schema_group")
        group_title = delim_entry.get("schema_group_title") or (
            f"Group {group_idx}" if group_idx is not None else "Unmapped"
        )

        if group_title != current_group_heading:
            if current_group_heading is not None:
                lines.append("---")
                lines.append("")
            lines.append(f"### {group_title}")
            lines.append("")
            current_group_heading = group_title

        name = str(delim_entry["delimiter"])
        kind = str(delim_entry["source_kind"])
        cat = str(delim_entry.get("schema_category", "UNMAPPED"))
        opt_tag = " [optional]" if delim_entry.get("is_optional_level") else ""
        total = int(delim_entry["total_count"])
        hint = delim_entry.get("template_hint")
        hint_suffix = (
            f" | template: `{_escape_inline_code(str(hint))}`" if hint else ""
        )
        lines.append(
            f"#### `{_escape_inline_code(name)}` ({kind}, `{_escape_inline_code(cat)}`{opt_tag}) "
            f"— total: {total}{hint_suffix}"
        )

        variants = delim_entry.get("variants", {})
        for var_key in sorted(
            variants.keys(),
            key=lambda k: (int(k.split("|", 1)[0]), k.split("|", 1)[1]),
        ):
            v = variants[var_key]
            level_label = v.get("level", "L0")
            has_eq = bool(v.get("has_equals", False))
            display_label = v.get("display_label") or _format_variant_display(
                name, has_eq
            )
            count = v["count"]
            file_note = _format_file_note(v)

            lines.append(
                f"- `{level_label}` | `{_escape_inline_code(str(display_label))}`: "
                f"**{count}** — files: {file_note}"
            )

        arity_hist = delim_entry.get("arity_histogram")
        if kind == "INI" and arity_hist:
            for bucket_key in _ARITY_BUCKETS:
                bucket = arity_hist.get(bucket_key)
                if not bucket:
                    continue
                b_count = bucket["count"]
                b_max = bucket.get("max_args")
                max_note = (
                    f" (max {b_max})"
                    if bucket_key == "3+" and isinstance(b_max, int) and b_max > 3
                    else ""
                )
                file_note = _format_file_note(bucket)
                sample_headers = bucket.get("sample_headers", [])
                if sample_headers:
                    rendered_samples = ", ".join(
                        f"`{_escape_inline_code(str(hdr))}`" for hdr in sample_headers
                    )
                    samples_note = f" — samples: {rendered_samples}"
                else:
                    samples_note = ""
                lines.append(
                    f"- Arity `{bucket_key}`{max_note}: **{b_count}** — "
                    f"files: {file_note}{samples_note}"
                )

        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _write_target_file(target: Path, content: str) -> None:
    """Write `content` solely to the explicitly provided `target` path."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _build_arg_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for the delimiter usage reporter."""
    parser = argparse.ArgumentParser(
        description="Analyze delimiter usage and header arity across .ini, .inc, and .str files."
    )
    parser.add_argument(
        "corpus_dir",
        type=Path,
        help="Directory containing .ini, .inc, and .str files.",
    )
    parser.add_argument(
        "--schema-header",
        type=Path,
        default=_DEFAULT_SCHEMA_HEADER,
        help="Path to schema.hpp for group/level mapping (default: auto-detected include/ini/schema.hpp).",
    )
    parser.add_argument(
        "--report-out",
        type=Path,
        default=Path("delimiter_usage_report.md"),
        help="Path to write the human-readable Markdown report (default: delimiter_usage_report.md).",
    )
    parser.add_argument(
        "--no-recursive",
        action="store_true",
        help="Only scan files directly inside corpus_dir without recursing into subdirectories.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for generating the human-readable delimiter usage report."""
    args = _build_arg_parser().parse_args(argv)
    data = analyze_corpus(
        args.corpus_dir,
        recursive=not args.no_recursive,
        schema_header=args.schema_header,
    )

    readable = render_readable_report(data)
    _write_target_file(args.report_out, readable)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
