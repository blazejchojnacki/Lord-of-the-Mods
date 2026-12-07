"""
@file tools/schema_suite/usage.py
@brief Corpus delimiter usage statistics, header arity histograms, and template inference for INI/INC files.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lotm.ini import (
    SUPPORTED_EXTENSIONS,
    AstNode,
    ConstructFile,
    ConstructLevel,
    DelimiterGroup,
    IniParseError,
    parse_ini,
)

from .loader import (
    _LEADING_EQUALS_RE,
    DEFAULT_SCHEMA_HEADER,
    SchemaCatalog,
    SchemaLocation,
    _collapse_ws,
    _normalize_equals_spacing,
    _normalize_lookup_key,
    _strip_all_equals_tokens,
    build_schema_catalog,
    is_extension_in_sync,
)

_ARITY_BUCKETS: tuple[str, ...] = ("0", "1", "2", "3+")
_ARITY_BUCKET_ORDER: dict[str, int] = {
    bucket: idx for idx, bucket in enumerate(_ARITY_BUCKETS)
}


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
    schema_location : SchemaLocation | None
        Matching group and level in the schema hierarchy, if found.
    total_count : int
        Total level-opening occurrences across all variants.
    variants : dict[str, VariantStats]
        Keyed by ``"<level>|<has_equals>"`` where ``has_equals`` is ``"eq"`` or ``"no_eq"``.
    arity_histogram : dict[str, ArityBucketStats]
        Keyed by ``"0"``, ``"1"``, ``"2"``, or ``"3+"`` for INI/INC delimiters.
    """

    delimiter: str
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
        arg_count: int = 0,
        sample_header: str = "",
    ) -> None:
        """Record a level-opening match for a schema level, `=` presence, and header arity."""
        if self.schema_location is None and schema_loc is not None:
            self.schema_location = schema_loc
        eq_tag = "eq" if has_equals else "no_eq"
        variant_key = f"{level}|{eq_tag}"
        stats = self.variants.get(variant_key)
        if stats is None:
            stats = VariantStats()
            self.variants[variant_key] = stats
        stats.record(file_label)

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

        formatted_arity = {
            bucket_key: self.arity_histogram[bucket_key].to_dict()
            for bucket_key in _ARITY_BUCKETS
            if bucket_key in self.arity_histogram
        }

        return {
            "delimiter": self.delimiter,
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
            "template_hint": _infer_arity_template(self),
        }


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
    if not stat.arity_histogram:
        return None

    eq_count = sum(v.count for k, v in stat.variants.items() if k.endswith("|eq"))
    no_eq_count = sum(v.count for k, v in stat.variants.items() if k.endswith("|no_eq"))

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
        _ARITY_BUCKET_ORDER[b] for b in stat.arity_histogram if b in _ARITY_BUCKET_ORDER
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


def _format_variant_display(delimiter: str, has_equals: bool) -> str:
    """Format a delimiter variant for human-readable output (e.g. `'Draw ='` or `'= FCurve'`)."""
    if delimiter.startswith("= "):
        return delimiter if has_equals else f"{delimiter} (no =)"
    if has_equals:
        return f"{delimiter} ="
    return delimiter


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
        grp_name = group.name or (
            catalog.group_names.get(schema_idx, f"Group{schema_idx}")
            if schema_idx is not None
            else "Unmapped"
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
    stats_map: dict[tuple[int, int, str], DelimiterStats],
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
        items: Sequence[AstNode],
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
            key = (stat_group_idx, stat_level_idx, delim_name)
            stat = stats_map.get(key)
            if stat is None:
                stat = DelimiterStats(
                    delimiter=delim_name,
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


def _iter_target_files(corpus_dir: Path, recursive: bool) -> list[Path]:
    """Return sorted `.ini` and `.inc` files under `corpus_dir`."""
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
) -> tuple[int, int, int, int, str]:
    """Sort by schema group, level, `schema.hpp` declaration order, canonical casing, then name."""
    if stat.schema_location is not None:
        grp_idx = stat.schema_location.group_idx
        lvl_idx = stat.schema_location.level_idx
        slot_key = (grp_idx, lvl_idx, _normalize_lookup_key(stat.delimiter))
        decl_idx = catalog.ini_declaration_order.get(slot_key, 9_999_999)
        exact_case = (
            0 if stat.delimiter == catalog.ini_declared_casing.get(slot_key) else 1
        )
        return (grp_idx, lvl_idx, decl_idx, exact_case, stat.delimiter)

    return (9_999, 9_999, 9_999_999, 1, stat.delimiter)


def analyze_corpus(
    corpus_dir: str | os.PathLike[str],
    *,
    recursive: bool = True,
    schema_header: str | os.PathLike[str] = DEFAULT_SCHEMA_HEADER,
) -> dict[str, Any]:
    """
    Analyze delimiter usage and block-header arity across `.ini` and `.inc` files.

    Parameters
    ----------
    corpus_dir : str | os.PathLike[str]
        Directory containing `.ini` and/or `.inc` files to inspect.
    recursive : bool, default=True
        Whether to search subdirectories recursively.
    schema_header : str | os.PathLike[str], default=DEFAULT_SCHEMA_HEADER
        Path to `schema.hpp` used to map delimiters and compute unused schema entries.

    Returns
    -------
    dict[str, Any]
        Structured diagnostic payload ready for Markdown report rendering.

    Raises
    ------
    FileNotFoundError
        If `corpus_dir` or `schema_header` does not exist.
    """
    root = Path(corpus_dir)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {root}")

    files = _iter_target_files(root, recursive=recursive)
    catalog = build_schema_catalog(Path(schema_header))
    extension_in_sync = is_extension_in_sync(catalog)
    stats_map: dict[tuple[int, int, str], DelimiterStats] = {}
    used_ini_slots: set[tuple[int, int, str]] = set()
    file_records: list[dict[str, Any]] = []
    ext_counts: dict[str, int] = defaultdict(int)

    for file_path in files:
        ext = file_path.suffix.lower()
        ext_counts[ext] += 1
        file_label = file_path.relative_to(root).as_posix()
        file_errors: list[str] = []
        recognized_start_level: int | None = None

        try:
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
            "schema_extension_mismatch": not extension_in_sync,
        },
        "unused_delimiters": {
            "ini": unused_ini,
        },
        "delimiters": [d.to_dict() for d in sorted_delims],
        "files": file_records,
    }
