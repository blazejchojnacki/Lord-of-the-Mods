"""
@file tools/schema_suite/evaluator.py
@brief Baseline corpus caching and isolated candidate schema evaluation via ConstructFile metadata.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import difflib
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from lotm.ini import (
    ConstructFile,
    ConstructLevel,
    DelimiterGroup,
    IniError,
    parse_ini,
)

from .loader import CandidateSchema

_INI_INC_EXTENSIONS = (".ini", ".inc")
_RESERVED_STRUCTURED_KEYS = frozenset({"end", "beginscript", "endscript"})


@dataclass(frozen=True)
class _CompiledPyRule:
    """Lightweight Python mirror of C++ `DelimiterRule` for candidate start-level recognition."""

    is_structured_value: bool
    match_tokens_lower: tuple[str, ...]


@dataclass(frozen=True)
class BaselineFile:
    """
    Cached source text and baseline AST parsed using unmodified built-in schema tables.

    Attributes
    ----------
    rel_path : str
        Relative POSIX path of the file inside the corpus directory.
    is_ini : bool
        True for `.ini` files (L0 recognition only); False for `.inc` files.
    content : str
        UTF-8 normalized source text (UTF-8 BOM stripped, Windows-1252 fallback applied).
    doc : ConstructFile
        Baseline AST parsed with built-in `.rodata` schemas.
    fatal_error : str | None
        Exception text if baseline parsing raised `IniParseError`.
    """

    rel_path: str
    is_ini: bool
    content: str
    doc: ConstructFile
    fatal_error: str | None = None


@dataclass
class GroupUsageStats:
    """
    Corpus hit counters for a single named candidate group.

    Attributes
    ----------
    group_name : str
        Candidate group name.
    level_count : int
        Number of schema levels in this group.
    optional_levels : tuple[int, ...]
        Sorted optional wrapper level indices in this group.
    files_matched : int
        Number of distinct `.ini`/`.inc` files that opened at least one top-level block in this group.
    top_level_blocks : int
        Total top-level `ConstructLevel` blocks matched by this group.
    """

    group_name: str
    level_count: int
    optional_levels: tuple[int, ...] = ()
    files_matched: int = 0
    top_level_blocks: int = 0


@dataclass(frozen=True)
class FileDivergence:
    """
    Comparison record for a file whose candidate parse differed from the built-in baseline.

    Attributes
    ----------
    rel_path : str
        Relative path of the `.ini` or `.inc` file inside the corpus.
    new_errors : list[str]
        Structural errors present in candidate that were absent in baseline.
    resolved_errors : list[str]
        Structural errors present in baseline that disappeared in candidate.
    ast_changed : bool
        True if the candidate AST differs structurally from the baseline AST.
    start_level_changed : bool
        True if recognized `start_level` changed.
    baseline_start_level : int
        Baseline `start_level`.
    candidate_start_level : int
        Candidate `start_level`.
    warnings_changed : bool
        True if style warnings differed between baseline and candidate.
    roundtrip_failed : bool
        True if `--check-roundtrip` detected serialization instability.
    fatal_error : str | None
        Native exception message if candidate parsing raised `IniParseError`.
    diff_excerpt : str
        Bounded unified diff comparing `baseline.print()` and `candidate.print()`.
    """

    rel_path: str
    new_errors: list[str] = field(default_factory=list)
    resolved_errors: list[str] = field(default_factory=list)
    ast_changed: bool = False
    start_level_changed: bool = False
    baseline_start_level: int = 0
    candidate_start_level: int = 0
    warnings_changed: bool = False
    roundtrip_failed: bool = False
    fatal_error: str | None = None
    diff_excerpt: str = ""

    @property
    def is_hard_failure(self) -> bool:
        """Return True if this divergence is an error regression, AST drift, start_level shift, or roundtrip fault."""
        return bool(
            self.fatal_error
            or self.new_errors
            or self.ast_changed
            or self.start_level_changed
            or self.roundtrip_failed
        )


@dataclass(frozen=True)
class CandidateEvaluation:
    """
    Corpus-wide comparison result for a `CandidateSchema` against the built-in baseline.

    Attributes
    ----------
    files_evaluated : int
        Total `.ini`/`.inc` files evaluated.
    baseline_fatal_skipped : int
        Number of corpus files skipped because baseline parsing itself raised `IniParseError`.
    divergences : list[FileDivergence]
        All files with error, AST, `start_level`, warning, or roundtrip differences.
    group_usage : list[GroupUsageStats]
        Per-named-group hit statistics in candidate schema declaration order.
    elapsed_ms : float
        Wall-clock evaluation time in milliseconds.
    """

    files_evaluated: int
    baseline_fatal_skipped: int
    divergences: list[FileDivergence]
    group_usage: list[GroupUsageStats]
    elapsed_ms: float

    @property
    def hard_failures(self) -> list[FileDivergence]:
        """Return divergences representing hard regressions or AST/start_level/roundtrip drift."""
        return [d for d in self.divergences if d.is_hard_failure]

    @property
    def warning_only_diffs(self) -> list[FileDivergence]:
        """Return divergences where only style warnings changed."""
        return [
            d for d in self.divergences if not d.is_hard_failure and d.warnings_changed
        ]

    @property
    def is_safe(self) -> bool:
        """Return True if zero hard failures were observed."""
        return len(self.hard_failures) == 0


def _find_comment_start(raw_line: str) -> int:
    """Mirror C++ `detail::find_comment_start`: find `;` or `//` outside quotes and `://`."""
    in_quotes = False
    n = len(raw_line)
    i = 0
    while i < n:
        ch = raw_line[i]
        if ch == "\\" and in_quotes and i + 1 < n and raw_line[i + 1] == '"':
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif not in_quotes:
            if ch == ";":
                return i
            if (
                ch == "/"
                and i + 1 < n
                and raw_line[i + 1] == "/"
                and (i == 0 or raw_line[i - 1] != ":")
            ):
                return i
        i += 1
    return -1


def _lex_line_tokens(raw_line: str) -> list[str]:
    """Mirror C++ `lex_line` `line_tokens` (splitting whitespace, `=`, and `:`)."""
    comment_pos = _find_comment_start(raw_line)
    code_part = raw_line if comment_pos < 0 else raw_line[:comment_pos]
    tokens: list[str] = []
    n = len(code_part)
    pos = 0
    while pos < n:
        while pos < n and code_part[pos].isspace():
            pos += 1
        if pos >= n:
            break
        ch = code_part[pos]
        if ch == "=" or ch == ":":
            tokens.append(ch)
            pos += 1
        else:
            start = pos
            while (
                pos < n
                and not code_part[pos].isspace()
                and code_part[pos] not in ("=", ":")
            ):
                pos += 1
            tokens.append(code_part[start:pos])
    return tokens


def _compile_py_group_rules(
    groups: Sequence[DelimiterGroup],
) -> list[list[list[_CompiledPyRule]]]:
    """Mirror `DelimiterGroup`'s pre-sorted rules for Python-side `.ini`/`.inc` recognition."""
    compiled_groups: list[list[list[_CompiledPyRule]]] = []
    for group in groups:
        compiled_levels: list[list[_CompiledPyRule]] = []
        for level_raws in group:
            rules: list[_CompiledPyRule] = []
            for raw in level_raws:
                toks = _lex_line_tokens(raw)
                if not toks:
                    continue
                is_sv = toks[0] == "="
                match_toks = tuple(t.lower() for t in toks if t != "=")
                if match_toks:
                    rules.append(
                        _CompiledPyRule(
                            is_structured_value=is_sv,
                            match_tokens_lower=match_toks,
                        )
                    )
            compiled_levels.append(rules)
        compiled_groups.append(compiled_levels)
    return compiled_groups


def _is_valid_structured_key(key: str) -> bool:
    """Mirror C++ `detail::is_valid_structured_key`."""
    if not key or key in ("=", ":"):
        return False
    first = key[0]
    if first in ("#", '"', ";") or key.startswith("//"):
        return False
    return key.lower() not in _RESERVED_STRUCTURED_KEYS


def _matches_py_level(
    line_tokens: list[str],
    level_rules: list[_CompiledPyRule],
) -> bool:
    """Mirror C++ `match_delimiter_rule` over a single compiled level."""
    token_count = len(line_tokens)
    if token_count == 0:
        return False

    valid_sv_key = _is_valid_structured_key(line_tokens[0])
    lower_tokens = [tok.lower() for tok in line_tokens]

    for rule in level_rules:
        k = len(rule.match_tokens_lower)
        if k == 0:
            continue

        line_idx = 0
        if rule.is_structured_value:
            if not valid_sv_key or token_count < k + 1:
                continue
            line_idx = 1
            if line_tokens[line_idx] == "=":
                line_idx += 1
            if token_count - line_idx < k:
                continue

        rule_idx = 0
        while rule_idx < k and line_idx < token_count:
            if rule_idx > 0 and line_tokens[line_idx] == "=":
                line_idx += 1
                continue
            if lower_tokens[line_idx] != rule.match_tokens_lower[rule_idx]:
                break
            rule_idx += 1
            line_idx += 1

        if rule_idx == k:
            return True

    return False


def _matches_with_optional_fallthrough(
    group: DelimiterGroup,
    group_levels: list[list[_CompiledPyRule]],
    start_schema_idx: int,
    line_tokens: list[str],
) -> bool:
    """Mirror C++ `match_with_optional_fallthrough` across optional wrapper levels."""
    idx = start_schema_idx
    total_levels = len(group_levels)
    while idx < total_levels:
        if _matches_py_level(line_tokens, group_levels[idx]):
            return True
        if not group.is_optional_level(idx):
            break
        idx += 1
    return False


def _recognize_candidate_start(
    content: str,
    is_ini: bool,
    candidate_groups: Sequence[DelimiterGroup],
    compiled_groups: list[list[list[_CompiledPyRule]]],
) -> tuple[int, int]:
    """Resolve `(initial_active_group, logical_start_level)` against the candidate schema."""
    for raw_line in content.splitlines():
        tokens = _lex_line_tokens(raw_line)
        if not tokens:
            continue
        for group_idx, group_levels in enumerate(compiled_groups):
            for level_idx, level_rules in enumerate(group_levels):
                if is_ini and level_idx > 0:
                    break
                if _matches_py_level(tokens, level_rules):
                    logical_depth = candidate_groups[group_idx].mandatory_depth_of(
                        level_idx
                    )
                    return group_idx, logical_depth
    return 0, 0


def _record_group_hits_for_doc(
    doc: ConstructFile,
    init_group: int,
    candidate_groups: Sequence[DelimiterGroup],
    compiled_groups: list[list[list[_CompiledPyRule]]],
    usage_stats: list[GroupUsageStats],
) -> None:
    """Attribute each top-level `ConstructLevel` in `doc` to the candidate group that matched it."""
    active_idx = init_group
    start_lvl = max(0, doc.start_level)
    matched_in_file: set[int] = set()

    for item in doc.items:
        if not isinstance(item, ConstructLevel):
            continue
        if item.property:
            sep = " = " if item.has_equals else " "
            header_text = f"{item.property}{sep}{item.delimiter}".strip()
        else:
            header_text = (
                f"{item.delimiter} =" if item.has_equals else item.delimiter
            ).strip()
        header_tokens = _lex_line_tokens(header_text)
        if not header_tokens:
            continue

        matched_group: int | None = None
        if 0 <= active_idx < len(compiled_groups):
            start_schema_idx = candidate_groups[
                active_idx
            ].first_schema_index_for_depth(start_lvl)
            if _matches_with_optional_fallthrough(
                candidate_groups[active_idx],
                compiled_groups[active_idx],
                start_schema_idx,
                header_tokens,
            ):
                matched_group = active_idx

        if matched_group is None:
            for grp_idx, grp_levels in enumerate(compiled_groups):
                start_schema_idx = candidate_groups[
                    grp_idx
                ].first_schema_index_for_depth(start_lvl)
                if _matches_with_optional_fallthrough(
                    candidate_groups[grp_idx],
                    grp_levels,
                    start_schema_idx,
                    header_tokens,
                ):
                    matched_group = grp_idx
                    active_idx = grp_idx
                    break

        if matched_group is not None:
            usage_stats[matched_group].top_level_blocks += 1
            matched_in_file.add(matched_group)

    for grp_idx in matched_in_file:
        usage_stats[grp_idx].files_matched += 1


def _read_normalized_text(file_path: Path) -> str:
    """Read raw bytes, strip UTF-8 BOM, and decode UTF-8 with Windows-1252 fallback."""
    raw = file_path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def load_baseline_corpus(
    corpus_dir: str | os.PathLike[str],
    *,
    recursive: bool = True,
) -> list[BaselineFile]:
    """
    Scan and parse all `.ini` and `.inc` files under `corpus_dir` using built-in schemas.

    Parameters
    ----------
    corpus_dir : str | os.PathLike[str]
        Root directory containing `.ini` and/or `.inc` files.
    recursive : bool, default=True
        Whether to recurse into subdirectories.

    Returns
    -------
    list[BaselineFile]
        Sorted list of cached baseline parses.

    Raises
    ------
    FileNotFoundError
        If `corpus_dir` does not exist or is not a directory.
    """
    root = Path(corpus_dir)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Corpus directory not found: {root}")

    iterator = root.rglob("*") if recursive else root.glob("*")
    paths = sorted(
        (
            p
            for p in iterator
            if p.is_file() and p.suffix.lower() in _INI_INC_EXTENSIONS
        ),
        key=lambda p: str(p).lower(),
    )

    records: list[BaselineFile] = []
    for path in paths:
        rel_path = path.relative_to(root).as_posix()
        is_ini = path.suffix.lower() == ".ini"
        content = _read_normalized_text(path)
        try:
            doc = parse_ini(rel_path, strict=False, file_content=content)
            records.append(
                BaselineFile(
                    rel_path=rel_path,
                    is_ini=is_ini,
                    content=content,
                    doc=doc,
                )
            )
        except IniError as exc:
            records.append(
                BaselineFile(
                    rel_path=rel_path,
                    is_ini=is_ini,
                    content=content,
                    doc=ConstructFile(),
                    fatal_error=str(exc),
                )
            )
    return records


def _build_diff_excerpt(
    baseline_text: str,
    candidate_text: str,
    max_lines: int = 24,
) -> str:
    """Build a bounded unified diff excerpt comparing baseline and candidate serialization."""
    diff_lines = list(
        difflib.unified_diff(
            baseline_text.splitlines(),
            candidate_text.splitlines(),
            fromfile="baseline",
            tofile="candidate",
            n=2,
            lineterm="",
        )
    )
    if not diff_lines:
        return ""
    if len(diff_lines) > max_lines:
        remaining = len(diff_lines) - max_lines
        return "\n".join(diff_lines[:max_lines] + [f"... ({remaining} more lines)"])
    return "\n".join(diff_lines)


def evaluate_candidate_schema(
    baseline_files: Sequence[BaselineFile],
    candidate: CandidateSchema,
    *,
    check_roundtrip: bool = False,
    capture_diffs: bool = True,
) -> CandidateEvaluation:
    """
    Evaluate a `CandidateSchema` across `baseline_files` using isolated `ConstructFile` metadata.

    Parameters
    ----------
    baseline_files : Sequence[BaselineFile]
        Cached corpus records produced by `load_baseline_corpus`.
    candidate : CandidateSchema
        Loaded and prevalidated candidate schema.
    check_roundtrip : bool, default=False
        If True, re-parses `candidate.print()` under the candidate schema to check idempotence.
    capture_diffs : bool, default=True
        If True, captures unified diff excerpts for files with AST or error divergences.

    Returns
    -------
    CandidateEvaluation
        Divergence diagnostics, per-named-group usage counts, and timing telemetry.
    """
    t0 = time.perf_counter()
    candidate_groups = candidate.compiled_groups
    compiled_py_rules = _compile_py_group_rules(candidate_groups)
    usage_stats = [
        GroupUsageStats(
            group_name=grp.name,
            level_count=len(grp.raw_levels),
            optional_levels=grp.optional_levels,
        )
        for grp in candidate.groups
    ]

    divergences: list[FileDivergence] = []
    evaluated_count = 0
    skipped_fatal = 0

    for base in baseline_files:
        if base.fatal_error is not None:
            skipped_fatal += 1
            continue

        evaluated_count += 1
        init_group, init_level = _recognize_candidate_start(
            base.content, base.is_ini, candidate_groups, compiled_py_rules
        )

        try:
            cand = ConstructFile(
                base.rel_path,
                candidate_groups,
                init_level,
                False,
                base.content,
                init_group,
            )
        except IniError as exc:
            divergences.append(
                FileDivergence(
                    rel_path=base.rel_path,
                    fatal_error=str(exc),
                )
            )
            continue

        _record_group_hits_for_doc(
            cand, init_group, candidate_groups, compiled_py_rules, usage_stats
        )

        base_errors = list(base.doc.errors)
        cand_errors = list(cand.errors)
        new_errors = [err for err in cand_errors if err not in base_errors]
        resolved_errors = [err for err in base_errors if err not in cand_errors]

        ast_changed = cand != base.doc
        start_level_changed = cand.start_level != base.doc.start_level
        warnings_changed = list(cand.warnings) != list(base.doc.warnings)

        roundtrip_failed = False
        if check_roundtrip:
            serialized = cand.print()
            rt_group, rt_level = _recognize_candidate_start(
                serialized, base.is_ini, candidate_groups, compiled_py_rules
            )
            try:
                reparsed = ConstructFile(
                    base.rel_path,
                    candidate_groups,
                    rt_level,
                    False,
                    serialized,
                    rt_group,
                )
                roundtrip_failed = reparsed.print() != serialized
            except IniError:
                roundtrip_failed = True

        if (
            new_errors
            or resolved_errors
            or ast_changed
            or start_level_changed
            or warnings_changed
            or roundtrip_failed
        ):
            diff_excerpt = ""
            if capture_diffs and (ast_changed or new_errors):
                diff_excerpt = _build_diff_excerpt(base.doc.print(), cand.print())
            divergences.append(
                FileDivergence(
                    rel_path=base.rel_path,
                    new_errors=new_errors,
                    resolved_errors=resolved_errors,
                    ast_changed=ast_changed,
                    start_level_changed=start_level_changed,
                    baseline_start_level=base.doc.start_level,
                    candidate_start_level=cand.start_level,
                    warnings_changed=warnings_changed,
                    roundtrip_failed=roundtrip_failed,
                    diff_excerpt=diff_excerpt,
                )
            )

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return CandidateEvaluation(
        files_evaluated=evaluated_count,
        baseline_fatal_skipped=skipped_fatal,
        divergences=divergences,
        group_usage=usage_stats,
        elapsed_ms=elapsed_ms,
    )
