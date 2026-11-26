"""
@file tools/delimiter_usage_report.py
@brief Standalone diagnostic tool to report delimiter usage across .ini, .inc, and .str files.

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lotm.ini import (
    SUPPORTED_EXTENSIONS,
    ConstructFile,
    ConstructLevel,
    DelimiterGroup,
    IniParseError,
    StrDocument,
    StrEntry,
    parse_ini,
    parse_str,
    recognize_structure,
)

_WS_RE = re.compile(r"\s+")
_EQUALS_TOKEN_RE = re.compile(r"\s*=\s*")
_LEADING_EQUALS_RE = re.compile(r"^=\s*(.+)$")
_GROUP_HEADER_COMMENT_RE = re.compile(r"//\s*Group\s+(\d+)(?:\s*-\s*(.+))?$")
_GROUP_LEVEL_ARRAY_RE = re.compile(
    r"inline\s+constexpr\s+auto\s+G(\d+)_L(\d+)\s*=\s*(?:compile_static_rules\s*\(\s*)?"
    r"std::to_array<std::string_view>\s*\(\s*\{(.*?)\}\s*\)\s*(?:\)\s*)?;",
    re.DOTALL,
)
_OPTIONAL_LEVEL_RE = re.compile(r"\{\s*G(\d+)_L(\d+)\s*,\s*true\s*\}")
_QUOTED_STR_RE = re.compile(r'"((?:\\.|[^"\\])*)"')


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
    """First matching position of a delimiter in the schema hierarchy (`G<group>:L<level>`)."""

    group_idx: int
    level_idx: int
    label: str
    group_title: str = ""
    is_optional: bool = False


@dataclass(frozen=True)
class SchemaCatalog:
    """Parsed `ConstructClass` and `StructuredValue` delimiter tables from `schema.hpp`."""

    class_lookup: dict[str, list[SchemaLocation]]
    structured_value_lookup: dict[str, tuple[str, list[SchemaLocation]]]
    group_titles: dict[int, str]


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
class DelimiterStats:
    """
    Aggregated usage statistics for a case-sensitive delimiter specification.

    Attributes
    ----------
    delimiter : str
        Case-sensitive delimiter string (e.g., ``"Object"``, ``"Draw"``, ``"= FCurve"``).
    source_kind : str
        Source table family (``"INI"`` or ``"STR"``).
    schema_location : SchemaLocation | None
        First matching group and level in the schema hierarchy, if found.
    total_count : int
        Total level-opening occurrences across all variants.
    variants : dict[str, VariantStats]
        Keyed by ``"<level>|<has_equals>"`` where ``has_equals`` is ``"eq"`` or ``"no_eq"``.
    """

    delimiter: str
    source_kind: str
    schema_location: SchemaLocation | None = None
    total_count: int = 0
    variants: dict[str, VariantStats] = field(default_factory=dict)

    def record_hit(
        self,
        level: int,
        has_equals: bool,
        file_label: str,
        schema_loc: SchemaLocation | None = None,
    ) -> None:
        """Record a level-opening match for a schema level and `=` presence."""
        if self.schema_location is None and schema_loc is not None:
            self.schema_location = schema_loc
        eq_tag = "eq" if has_equals else "no_eq"
        variant_key = f"{level}|{eq_tag}"
        stats = self.variants.get(variant_key)
        if stats is None:
            stats = VariantStats()
            self.variants[variant_key] = stats
        stats.record(file_label)
        self.total_count += 1

    def to_dict(self) -> dict[str, Any]:
        """Serialize delimiter statistics into a dictionary."""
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
        return {
            "delimiter": self.delimiter,
            "source_kind": self.source_kind,
            "schema_category": self.schema_location.label if self.schema_location else "UNMAPPED",
            "schema_group": self.schema_location.group_idx if self.schema_location else None,
            "schema_group_title": self.schema_location.group_title if self.schema_location else "",
            "schema_level": self.schema_location.level_idx if self.schema_location else None,
            "is_optional_level": self.schema_location.is_optional if self.schema_location else False,
            "total_count": self.total_count,
            "variants": formatted_variants,
        }


def _collapse_ws(text: str) -> str:
    """Normalize internal whitespace runs to single spaces while preserving casing."""
    return _WS_RE.sub(" ", text.strip())


def _normalize_equals_spacing(text: str) -> str:
    """Normalize spacing around '=' to `' = '` while preserving casing."""
    return _collapse_ws(_EQUALS_TOKEN_RE.sub(" = ", text))


def _strip_trailing_equals_token(text: str) -> str:
    """Strip trailing standalone `'='` tokens while preserving case and internal tokens."""
    norm = _normalize_equals_spacing(text)
    if not norm:
        return ""
    parts = norm.split(" ")
    while parts and parts[-1] == "=":
        parts.pop()
    return " ".join(parts).strip() or norm


def _strip_all_equals_tokens(text: str) -> str:
    """Remove all standalone `'='` tokens for case-insensitive `ConstructClass` comparison."""
    norm = _normalize_equals_spacing(text)
    if not norm:
        return ""
    return " ".join(part for part in norm.split(" ") if part != "=").strip()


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


def _extract_group_titles(raw_hpp: str) -> dict[int, str]:
    """Extract `// Group <N> - <Title>` headings from `schema.hpp`."""
    titles: dict[int, str] = {}
    for line in raw_hpp.splitlines():
        m = _GROUP_HEADER_COMMENT_RE.search(line.strip())
        if m:
            grp_idx = int(m.group(1))
            desc = (m.group(2) or "").strip()
            titles[grp_idx] = f"Group {grp_idx} — {desc}" if desc else f"Group {grp_idx}"
    return titles


def _build_schema_catalog_from_header(
    schema_header: Path = _DEFAULT_SCHEMA_HEADER,
) -> SchemaCatalog:
    """
    Build lookup tables mapping active `G<g>_L<l>` `ConstructClass` and `StructuredValue`
    delimiters (including optional wrapper level markers) from `schema.hpp` (or sibling
    `schema_tables.hpp`) to their `SchemaLocation` entries in declaration order.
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

    group_titles = _extract_group_titles(raw_hpp)
    optional_pairs = {
        (int(m.group(1)), int(m.group(2)))
        for m in _OPTIONAL_LEVEL_RE.finditer(cleaned_hpp)
    }

    class_lookup: dict[str, list[SchemaLocation]] = defaultdict(list)
    sv_locs: dict[str, list[SchemaLocation]] = defaultdict(list)
    sv_canonical: dict[str, str] = {}

    entries: list[tuple[int, int, str]] = []
    for match in _GROUP_LEVEL_ARRAY_RE.finditer(cleaned_hpp):
        group_idx = int(match.group(1))
        level_idx = int(match.group(2))
        body = match.group(3)
        for q_match in _QUOTED_STR_RE.finditer(body):
            raw_token = q_match.group(1).encode("utf-8").decode("unicode_escape")
            entries.append((group_idx, level_idx, raw_token))

    entries.sort(key=lambda item: (item[0], item[1]))
    for group_idx, level_idx, raw_token in entries:
        title = group_titles.get(group_idx, f"Group {group_idx}")
        loc = SchemaLocation(
            group_idx=group_idx,
            level_idx=level_idx,
            label=f"G{group_idx}:L{level_idx}",
            group_title=title,
            is_optional=(group_idx, level_idx) in optional_pairs,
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

        base_ci = _strip_trailing_equals_token(raw_token).lower()
        if base_ci and loc not in class_lookup[base_ci]:
            class_lookup[base_ci].append(loc)

    structured_value_lookup = {
        rhs_ci: (sv_canonical[rhs_ci], locs) for rhs_ci, locs in sv_locs.items()
    }
    return SchemaCatalog(
        class_lookup=dict(class_lookup),
        structured_value_lookup=structured_value_lookup,
        group_titles=group_titles,
    )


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
    raw_text = block._class.strip() if block._class.strip() else block.canonical_class.strip()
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
) -> tuple[str, bool, SchemaLocation | None]:
    """
    Return `(case_sensitive_delimiter, has_equals, matched_schema_loc)` for a `ConstructLevel`.

    Evaluates `ConstructClass` matches at `schema_level` first so class delimiters
    (such as `Alpha = FCurve` at `G4:L2`) take precedence over `StructuredValue` rules
    (`= FCurve` / `= OVERRIDE` at `G4:L3`), matching C++ `match_delimiter_rule()`.
    """
    base_delim, class_has_equals = _extract_class_delimiter_and_equals(block)
    if not base_delim:
        return "", False, None

    class_candidates = catalog.class_lookup.get(base_delim.lower())
    if class_candidates:
        if preferred_group_idx is not None:
            for loc in class_candidates:
                if loc.group_idx == preferred_group_idx and loc.level_idx == schema_level:
                    return base_delim, class_has_equals, loc
        for loc in class_candidates:
            if loc.level_idx == schema_level:
                return base_delim, class_has_equals, loc

    sv_key = _collapse_ws(block.name).lower()
    if sv_key and sv_key in catalog.structured_value_lookup:
        sv_display, sv_candidates = catalog.structured_value_lookup[sv_key]
        sv_loc = _pick_preferred_location(
            sv_candidates, schema_level, preferred_group_idx
        )
        return sv_display, (not block.missing_equals), sv_loc

    fallback_loc = _pick_preferred_location(
        class_candidates, schema_level, preferred_group_idx
    )
    return base_delim, class_has_equals, fallback_loc


def _format_variant_display(delimiter: str, has_equals: bool) -> str:
    """Format a delimiter variant for human-readable output (e.g. `'Draw ='` or `'= FCurve'`)."""
    if delimiter.startswith("= "):
        return delimiter if has_equals else f"{delimiter} (no =)"
    if has_equals:
        return f"{delimiter} ="
    return delimiter


def _normalize_lookup_key(raw_delim: str) -> str:
    """Normalize a raw delimiter specification into a case-insensitive lookup key."""
    norm = _normalize_equals_spacing(raw_delim)
    leading = _LEADING_EQUALS_RE.match(norm)
    if leading:
        return f"= {leading.group(1).strip()}".lower()
    return _strip_trailing_equals_token(raw_delim).lower()


def _resolve_fallback_location(
    doc: ConstructFile,
    case_sensitive_delim: str,
    schema_level: int,
    group_titles: dict[int, str],
) -> SchemaLocation | None:
    """Resolve a `SchemaLocation` from `doc.delimiters` (`list[DelimiterGroup]`) when unmapped in `schema.hpp`."""
    target_ci = _normalize_lookup_key(case_sensitive_delim)
    if not target_ci:
        return None

    first_match: SchemaLocation | None = None
    for group in doc.delimiters:
        schema_idx = group.schema_index
        grp_idx = schema_idx if schema_idx is not None else 9_998
        grp_prefix = f"G{schema_idx}" if schema_idx is not None else "G?"
        grp_title = (
            group_titles.get(schema_idx, f"Group {schema_idx}")
            if schema_idx is not None
            else "Unmapped Group"
        )
        for lvl_idx, level_items in enumerate(group):
            for raw_delim in level_items:
                if _normalize_lookup_key(raw_delim) == target_ci:
                    loc = SchemaLocation(
                        group_idx=grp_idx,
                        level_idx=lvl_idx,
                        label=f"{grp_prefix}:L{lvl_idx}",
                        group_title=grp_title,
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
    stats_map: dict[tuple[str, str], DelimiterStats],
    file_errors: list[str],
) -> None:
    """Walk a parsed `.ini` or `.inc` AST using `DelimiterGroup` optional-level fallthrough."""
    for err in doc.errors:
        file_errors.append(err)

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
        items: Any,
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
                    matched_schema_idx = (
                        matched if matched is not None else schema_idx
                    )
                else:
                    matched_schema_idx = schema_idx

            preferred_grp_idx = (
                block_group.schema_index if block_group is not None else None
            )
            delim_name, has_equals, resolved_loc = _canonical_delimiter_and_equals(
                item, catalog, matched_schema_idx, preferred_grp_idx
            )
            if not delim_name:
                continue

            loc = resolved_loc or _resolve_fallback_location(
                doc, delim_name, matched_schema_idx, catalog.group_titles
            )
            key = ("INI", delim_name)

            stat = stats_map.get(key)
            if stat is None:
                stat = DelimiterStats(
                    delimiter=delim_name,
                    source_kind="INI",
                    schema_location=loc,
                )
                stats_map[key] = stat

            stat.record_hit(
                level=matched_schema_idx,
                has_equals=has_equals,
                file_label=file_label,
                schema_loc=loc,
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
    stats_map: dict[tuple[str, str], DelimiterStats],
    file_errors: list[str],
) -> None:
    """Collect `.str` localization category delimiters (`StrEntry.category`)."""
    for err in doc.errors:
        file_errors.append(err)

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

        key = ("STR", delim_name)
        stat = stats_map.get(key)
        if stat is None:
            stat = DelimiterStats(
                delimiter=delim_name,
                source_kind="STR",
                schema_location=SchemaLocation(
                    group_idx=10_000,
                    level_idx=0,
                    label="STR",
                    group_title="STR Delimiters",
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


def _delimiter_sort_key(stat: DelimiterStats) -> tuple[int, int, str, str]:
    """Sort by first matching schema group, then level, then case-sensitive delimiter name."""
    if stat.schema_location is not None:
        return (
            stat.schema_location.group_idx,
            stat.schema_location.level_idx,
            stat.delimiter,
            stat.source_kind,
        )
    return (9_999, 9_999, stat.delimiter, stat.source_kind)


def analyze_corpus(
    corpus_dir: str | os.PathLike[str],
    *,
    recursive: bool = True,
    schema_header: str | os.PathLike[str] = _DEFAULT_SCHEMA_HEADER,
) -> dict[str, Any]:
    """
    Analyze delimiter usage across `.ini`, `.inc`, and `.str` files in a directory.

    Parameters
    ----------
    corpus_dir : str | os.PathLike[str]
        Directory containing `.ini`, `.inc`, and/or `.str` files to inspect.
    recursive : bool, default=True
        Whether to search subdirectories recursively.
    schema_header : str | os.PathLike[str], default=_DEFAULT_SCHEMA_HEADER
        Path to `schema.hpp` used to map delimiters to their first `G<group>:L<level>`.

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
    stats_map: dict[tuple[str, str], DelimiterStats] = {}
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
                _collect_str_hits(str_doc, file_label, stats_map, file_errors)
                recognized_start_level = 0
            else:
                if ext == ".inc":
                    _, recognized_start_level = recognize_structure(file_path)
                else:
                    recognized_start_level = 0
                ini_doc = parse_ini(file_path, strict=False)
                _collect_ini_or_inc_hits(
                    ini_doc,
                    file_label,
                    catalog,
                    stats_map,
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

    sorted_delims = sorted(stats_map.values(), key=_delimiter_sort_key)

    return {
        "corpus_dir": str(root.resolve()),
        "recursive": recursive,
        "summary": {
            "files_scanned": len(files),
            "by_extension": dict(sorted(ext_counts.items())),
            "unique_delimiters": len(sorted_delims),
            "files_with_errors": sum(1 for r in file_records if r["errors"]),
        },
        "delimiters": [d.to_dict() for d in sorted_delims],
        "files": file_records,
    }


def render_readable_report(report_data: dict[str, Any]) -> str:
    """
    Render a human-readable Markdown report grouped clearly by schema group and level.

    Parameters
    ----------
    report_data : dict[str, Any]
        Diagnostic dictionary returned by `analyze_corpus`.

    Returns
    -------
    str
        Formatted Markdown report delimited by schema group, showing per-delimiter counts
        split by level, case variant, and `=` presence, listing file paths only when a
        variant occurs in at most 3 files.

    Examples
    --------
    >>> text = render_readable_report({
    ...     "corpus_dir": "/tmp/mod",
    ...     "summary": {"files_scanned": 1, "by_extension": {".ini": 1}, "unique_delimiters": 1, "files_with_errors": 0},
    ...     "delimiters": [{
    ...         "delimiter": "Draw",
    ...         "source_kind": "INI",
    ...         "schema_category": "G4:L2",
    ...         "schema_group": 4,
    ...         "schema_group_title": "Group 4 — Object",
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
    ...     }],
    ...     "files": [],
    ... })
    >>> "### Group 4 — Object" in text
    True
    """
    summary = report_data.get("summary", {})
    lines: list[str] = [
        "## Delimiter Usage Report",
        "",
        f"- **Corpus:** `{report_data.get('corpus_dir', '')}`",
        f"- **Files Scanned:** {summary.get('files_scanned', 0)}",
        f"- **By Extension:** `{json.dumps(summary.get('by_extension', {}), sort_keys=True)}`",
        f"- **Unique Delimiters Observed:** {summary.get('unique_delimiters', 0)}",
        f"- **Files With Parser Errors:** {summary.get('files_with_errors', 0)}",
        "",
    ]

    delimiters = report_data.get("delimiters", [])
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

        name = delim_entry["delimiter"]
        kind = delim_entry["source_kind"]
        cat = delim_entry.get("schema_category", "UNMAPPED")
        opt_tag = " [optional]" if delim_entry.get("is_optional_level") else ""
        total = delim_entry["total_count"]
        lines.append(
            f"#### `{name}` ({kind}, first match: `{cat}`{opt_tag}) — total: {total}"
        )

        variants = delim_entry.get("variants", {})
        for var_key in sorted(
            variants.keys(),
            key=lambda k: (int(k.split("|", 1)[0]), k.split("|", 1)[1]),
        ):
            v = variants[var_key]
            level_label = v.get("level", "L0")
            has_eq = bool(v.get("has_equals", False))
            display_label = v.get("display_label") or _format_variant_display(name, has_eq)
            count = v["count"]
            exceeded = v.get("distinct_file_cap_exceeded", False)
            sample_files = v.get("sample_files", [])

            if exceeded:
                file_note = ">3 files"
            elif sample_files:
                file_note = ", ".join(f"`{f}`" for f in sample_files)
            else:
                file_note = "none"

            lines.append(
                f"- `{level_label}` | `{display_label}`: **{count}** — files: {file_note}"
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
        description="Analyze delimiter usage across .ini, .inc, and .str files."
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
        help="Path to schema.hpp for G<group>:L<level> mapping (default: auto-detected include/ini/schema.hpp).",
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
