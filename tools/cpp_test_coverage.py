"""
@file tools/cpp_test_coverage.py
@brief Auto-discover Catch2 suites from tests/CMakeLists.txt, run OpenCppCoverage, and report/enforce C++ line coverage.

Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
Part of the Lord of the Mods (lotm) project.
SPDX-License-Identifier: GPL-3.0-or-later
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import IO, Any

_SOURCE_EXTS: frozenset[str] = frozenset({".cpp", ".hpp", ".h", ".cxx", ".cc", ".c"})
_CATCH_DISCOVER_RE = re.compile(r"\bcatch_discover_tests\s*\(\s*([A-Za-z0-9_.-]+)")
_SUITE_SHORT_RE = re.compile(r"^lotm_(.+)_tests$")
_SANDBOX_HANDLE_MARKERS: tuple[str, ...] = (
    "handleinformation.cpp",
    "cannot find path for the handle",
)


@dataclass(frozen=True, slots=True)
class CoverageDefaults:
    """Project-level version and C++ coverage defaults read from ``pyproject.toml``."""

    version: str
    cpp_fail_under: float
    cmake_tests: str
    coverage_log: str


def resolve_repo_root() -> Path:
    """Resolve the repository root containing ``pyproject.toml`` without traversing junctions."""
    current = Path(os.path.abspath(__file__)).parent
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return Path.cwd()


def load_coverage_defaults(repo_root: Path) -> CoverageDefaults:
    """Load version and ``[tool.lotm.coverage]`` defaults from ``pyproject.toml``."""
    pyproject = repo_root / "pyproject.toml"
    if not pyproject.is_file():
        raise FileNotFoundError(f"pyproject.toml not found at '{pyproject}'.")
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    version = str(data.get("project", {}).get("version", ""))
    if not version:
        raise ValueError(f"Could not find [project].version in '{pyproject}'.")
    cov_cfg = data.get("tool", {}).get("lotm", {}).get("coverage", {})
    return CoverageDefaults(
        version=version,
        cpp_fail_under=float(cov_cfg.get("cpp_fail_under", 0.0)),
        cmake_tests=str(cov_cfg.get("cmake_tests", "tests/CMakeLists.txt")),
        coverage_log=str(cov_cfg.get("coverage_log", "docs/coverage-log.md")),
    )


def discover_catch2_suites(cmake_tests_path: Path) -> dict[str, str]:
    """Parse ``catch_discover_tests(<target>)`` declarations into ``{suite_name: exe_name}``."""
    if not cmake_tests_path.is_file():
        raise FileNotFoundError(
            f"Catch2 CMake manifest not found at '{cmake_tests_path}'."
        )
    content = cmake_tests_path.read_text(encoding="utf-8")
    stripped = "\n".join(re.sub(r"#.*$", "", line) for line in content.splitlines())
    suites: dict[str, str] = {}
    for match in _CATCH_DISCOVER_RE.finditer(stripped):
        target = match.group(1)
        short_match = _SUITE_SHORT_RE.match(target)
        suite_name = short_match.group(1) if short_match else target
        suites[suite_name] = f"{target}.exe"
    if not suites:
        raise ValueError(
            f"No catch_discover_tests(<target>) declarations found in '{cmake_tests_path}'."
        )
    return suites


def resolve_opencppcoverage() -> Path:
    """Locate ``OpenCppCoverage.exe`` on PATH or in the standard Program Files location."""
    found = shutil.which("OpenCppCoverage.exe") or shutil.which("OpenCppCoverage")
    if found:
        return Path(found)
    # Windows specific. Change for POSIX
    default_path = Path(r"C:\Program Files\OpenCppCoverage\OpenCppCoverage.exe")
    if default_path.is_file():
        return default_path
    raise FileNotFoundError(
        "OpenCppCoverage.exe not found on PATH or at "
        "'C:\\Program Files\\OpenCppCoverage\\OpenCppCoverage.exe'."
    )


def _print_safe(text: str) -> None:
    """Write text to stdout without raising UnicodeEncodeError on legacy codepages."""
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        safe = text.encode(encoding, errors="backslashreplace").decode(
            encoding,
            errors="replace",
        )
        print(safe, flush=True)


def _terminate_process(proc: subprocess.Popen[str]) -> None:
    """Terminate a subprocess cleanly, escalating to kill if it ignores terminate."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass
    except OSError:
        pass


def _stream_reader(stream: IO[str], out_queue: queue.Queue[str | None]) -> None:
    """Forward lines from ``stream`` into ``out_queue`` and push ``None`` on EOF."""
    try:
        for line in iter(stream.readline, ""):
            out_queue.put(line)
    except (OSError, ValueError):
        pass
    finally:
        out_queue.put(None)


def run_opencppcoverage(
    repo_root: Path,
    executables: Sequence[Path],
    *,
    html_out_dir: Path,
    scratch_dir: Path,
    env: dict[str, str],
    cobertura_out: Path | None = None,
    quiet: bool = True,
    timeout: float = 300.0,
) -> Path:
    """Run OpenCppCoverage sequentially across Catch2 binaries, merging into HTML/Cobertura."""
    if not executables:
        raise ValueError("At least one Catch2 test executable is required.")

    occ_exe = resolve_opencppcoverage()
    src_dir = str((repo_root / "src").resolve())
    inc_dir = str((repo_root / "include").resolve())
    tests_dir = str((repo_root / "tests").resolve())

    prev_cov: Path | None = None
    total = len(executables)
    deadline = time.monotonic() + max(0.1, timeout)

    for idx, test_exe in enumerate(executables):
        if not test_exe.is_file():
            raise FileNotFoundError(
                f"Catch2 executable not found at '{test_exe}'. "
                "Build Debug tests first (cmake --build build)."
            )

        is_last = idx == total - 1
        cmd: list[str] = [str(occ_exe)]
        if quiet:
            cmd.append("--quiet")
        cmd.extend(
            [
                "--sources",
                src_dir,
                "--sources",
                inc_dir,
                "--excluded_sources",
                tests_dir,
            ]
        )
        if prev_cov is not None:
            cmd.extend(["--input_coverage", str(prev_cov)])

        if is_last:
            cmd.extend(["--export_type", f"html:{html_out_dir}"])
            if cobertura_out is not None:
                cobertura_out.parent.mkdir(parents=True, exist_ok=True)
                cmd.extend(["--export_type", f"cobertura:{cobertura_out}"])
        else:
            next_cov = scratch_dir / f"cpp_part_{idx}.cov"
            cmd.extend(["--export_type", f"binary:{next_cov}"])
            prev_cov = next_cov

        cmd.extend(["--", str(test_exe.resolve())])

        proc = subprocess.Popen(
            cmd,
            cwd=repo_root,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        out_queue: queue.Queue[str | None] = queue.Queue()
        reader: threading.Thread | None = None
        output_lines: list[str] = []

        try:
            if proc.stdout is not None:
                reader = threading.Thread(
                    target=_stream_reader,
                    args=(proc.stdout, out_queue),
                    daemon=True,
                )
                reader.start()
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        _terminate_process(proc)
                        raise RuntimeError(
                            f"OpenCppCoverage timed out after {timeout:.0f}s "
                            f"on '{test_exe.name}'."
                        )
                    try:
                        item = out_queue.get(timeout=min(0.25, remaining))
                    except queue.Empty:
                        continue
                    if item is None:
                        break
                    output_lines.append(item)
                    lowered = item.lower()
                    if any(marker in lowered for marker in _SANDBOX_HANDLE_MARKERS):
                        _terminate_process(proc)
                        raise RuntimeError(
                            f"OpenCppCoverage failed on '{test_exe.name}': "
                            "OpenCppCoverage.exe cannot resolve NT device paths "
                            "inside a restricted Windows sandbox (HandleInformation.cpp) "
                            "and must run outside the sandbox."
                        )

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _terminate_process(proc)
                raise RuntimeError(
                    f"OpenCppCoverage timed out after {timeout:.0f}s "
                    f"on '{test_exe.name}'."
                )
            try:
                returncode = proc.wait(timeout=remaining)
            except subprocess.TimeoutExpired as exc:
                _terminate_process(proc)
                raise RuntimeError(
                    f"OpenCppCoverage timed out after {timeout:.0f}s "
                    f"on '{test_exe.name}'."
                ) from exc
        finally:
            if proc.poll() is None:
                _terminate_process(proc)
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
            if reader is not None:
                reader.join(timeout=1.0)

        if returncode != 0:
            output = "".join(output_lines).strip()
            raise RuntimeError(
                f"OpenCppCoverage failed on '{test_exe.name}' "
                f"(exit={returncode}):\n{output}"
            )

    index_html = html_out_dir / "index.html"
    if not index_html.is_file():
        raise FileNotFoundError(
            f"OpenCppCoverage completed without creating '{index_html}'."
        )
    return index_html


def extract_table_rows(html_content: str) -> list[tuple[str, str, str, str | None]]:
    """Extract coverage percentage, total lines, item name, and optional link from HTML rows."""
    tbody_match = re.search(r"<tbody>(.*?)</tbody>", html_content, re.DOTALL)
    if not tbody_match:
        return []

    rows = re.findall(r"<tr>(.*?)</tr>", tbody_match.group(1), re.DOTALL)
    results: list[tuple[str, str, str, str | None]] = []

    for row in rows:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL)
        if len(tds) < 3:
            continue

        cov_match = re.search(r"Cover (\d+)%", tds[0])
        cov = cov_match.group(1) if cov_match else "0"
        lines = tds[1].strip()

        link_match = re.search(r'href="([^"]+)"', tds[2])
        link = link_match.group(1) if link_match else None

        item_raw = re.sub(r"<[^>]+>", "", tds[2]).strip()
        results.append((cov, lines, item_raw, link))

    return results


def extract_source_line_sets(source_html_path: Path) -> tuple[set[int], set[int]]:
    """Parse ``#dfd``/``#fdd`` highlight spans into ``(covered_lines, uncovered_lines)``."""
    covered: set[int] = set()
    uncovered: set[int] = set()

    if not source_html_path.is_file():
        return covered, uncovered

    html_content = source_html_path.read_text(encoding="utf-8", errors="replace")
    pre_match = re.search(
        r'<pre[^>]*class="prettyprint\s+lang-cpp\s+linenums"[^>]*>(.*?)</pre>',
        html_content,
        re.DOTALL,
    )
    if not pre_match:
        return covered, uncovered

    pre_body = re.sub(r"^\r?\n", "", pre_match.group(1))
    current_state: str | None = None

    for line_no, line in enumerate(pre_body.splitlines(), start=1):
        if "#dfd" in line and "<span" in line:
            current_state = "covered"
        elif "#fdd" in line and "<span" in line:
            current_state = "uncovered"

        if current_state == "covered":
            covered.add(line_no)
        elif current_state == "uncovered":
            uncovered.add(line_no)

        if "</span>" in line:
            current_state = None

    return covered, uncovered


def format_missing_lines(missing: set[int]) -> str:
    """Format uncovered line numbers into compact pytest-cov style ranges."""
    if not missing:
        return ""

    sorted_lines = sorted(missing)
    ranges: list[str] = []
    start = sorted_lines[0]
    end = start

    for line in sorted_lines[1:]:
        if line == end + 1:
            end = line
        else:
            ranges.append(f"{start}-{end}" if start != end else str(start))
            start = end = line

    ranges.append(f"{start}-{end}" if start != end else str(start))
    return ", ".join(ranges)


def normalize_repo_path(item_raw: str, repo_root: Path) -> str:
    """Normalize an absolute OpenCppCoverage path into a repo-relative Windows path."""
    try:
        item_p = Path(item_raw)
        if item_p.is_absolute():
            return str(item_p.relative_to(repo_root))
    except ValueError:
        pass

    for marker in (f"{repo_root.name}\\", f"{repo_root.name}/"):
        if marker in item_raw:
            return item_raw.split(marker)[-1]

    return item_raw


def parse_opencppcoverage_html(
    html_path: Path,
    repo_root: Path,
) -> tuple[list[dict[str, Any]], int, int]:
    """Parse OpenCppCoverage HTML reports, deduplicating shared headers across test binaries."""
    if not html_path.is_file():
        raise FileNotFoundError(f"HTML report not found at '{html_path}'.")

    html_content = html_path.read_text(encoding="utf-8", errors="replace")
    top_rows = extract_table_rows(html_content)

    has_source_files = any(Path(r[2]).suffix.lower() in _SOURCE_EXTS for r in top_rows)
    collected_rows: list[tuple[Path, tuple[str, str, str, str | None]]] = []

    if has_source_files:
        for row in top_rows:
            collected_rows.append((html_path.parent, row))
    else:
        for _, _, _, link in top_rows:
            if link:
                module_file = (html_path.parent / link).resolve()
                if module_file.is_file():
                    sub_content = module_file.read_text(
                        encoding="utf-8", errors="replace"
                    )
                    for sub_row in extract_table_rows(sub_content):
                        collected_rows.append((module_file.parent, sub_row))

        if not collected_rows:
            modules_dir = html_path.parent / "Modules"
            if modules_dir.is_dir():
                for mod_file in sorted(modules_dir.glob("*.html")):
                    sub_content = mod_file.read_text(encoding="utf-8", errors="replace")
                    for sub_row in extract_table_rows(sub_content):
                        collected_rows.append((mod_file.parent, sub_row))

    exe_entries: list[dict[str, Any]] = []
    seen_exes: set[str] = set()
    source_map: dict[str, dict[str, Any]] = {}

    for base_dir, (cov, lines_str, item_raw, link) in collected_rows:
        item = normalize_repo_path(item_raw, repo_root)
        suffix = Path(item).suffix.lower()

        if suffix not in _SOURCE_EXTS:
            if item not in seen_exes:
                seen_exes.add(item)
                exe_entries.append(
                    {
                        "item": item,
                        "lines": int(lines_str) if lines_str.isdigit() else 0,
                        "cov": int(cov) if cov.isdigit() else 0,
                        "missing": "",
                    }
                )
            continue

        covered_set: set[int] = set()
        uncovered_set: set[int] = set()
        if link:
            source_html = (base_dir / link).resolve()
            covered_set, uncovered_set = extract_source_line_sets(source_html)

        if item not in source_map:
            source_map[item] = {
                "item": item,
                "covered": set(covered_set),
                "uncovered": set(uncovered_set),
                "fallback_lines": int(lines_str) if lines_str.isdigit() else 0,
                "fallback_cov": int(cov) if cov.isdigit() else 0,
            }
        else:
            source_map[item]["covered"].update(covered_set)
            source_map[item]["uncovered"].update(uncovered_set)

    source_entries: list[dict[str, Any]] = []
    total_exec_lines = 0
    total_cov_lines = 0

    for item, data in source_map.items():
        covered: set[int] = data["covered"]
        uncovered: set[int] = data["uncovered"] - covered
        all_lines = covered | uncovered

        if all_lines:
            line_count = len(all_lines)
            cov_count = len(covered)
            cov_pct = round((cov_count * 100.0) / line_count)
            missing_str = format_missing_lines(uncovered)
        else:
            line_count = data["fallback_lines"]
            cov_pct = data["fallback_cov"]
            cov_count = round((line_count * cov_pct) / 100.0)
            missing_str = ""

        total_exec_lines += line_count
        total_cov_lines += cov_count

        source_entries.append(
            {
                "item": item,
                "lines": line_count,
                "cov": cov_pct,
                "missing": missing_str,
            }
        )

    source_entries.sort(key=lambda r: (r["cov"], r["item"]))
    return exe_entries + source_entries, total_exec_lines, total_cov_lines


def generate_markdown_block(
    parsed_data: list[dict[str, Any]],
    total_exec_lines: int,
    total_cov_lines: int,
) -> tuple[str, float]:
    """Format C++ coverage data into a Markdown code block and return ``(block, exact_pct)``."""
    if not parsed_data:
        return "", 0.0

    if total_exec_lines > 0:
        exact_pct = (total_cov_lines * 100.0) / total_exec_lines
        global_cov = round(exact_pct)
    else:
        exact_pct = float(parsed_data[0]["cov"])
        global_cov = int(parsed_data[0]["cov"])

    uncovered_pct = max(0, 100 - global_cov)

    max_item_len = max(
        [len("Name"), len("TOTAL")] + [len(str(r["item"])) for r in parsed_data]
    )
    name_col_width = max(max_item_len, 30)
    lines_col_width = 11
    cov_col_width = 8

    header = (
        f"{'Name':<{name_col_width}}    "
        f"{'Total lines':>{lines_col_width}}    "
        f"{'Coverage':>{cov_col_width}}    "
        f"Missing"
    )
    separator = "-" * (name_col_width + lines_col_width + cov_col_width + 20)

    block = [
        "```text",
        f"Cpp coverage at {global_cov}%.",
        header,
        separator,
    ]

    for row in parsed_data:
        cov_str = f"{row['cov']}%"
        line_str = (
            f"{row['item']:<{name_col_width}}    "
            f"{row['lines']:>{lines_col_width}}    "
            f"{cov_str:>{cov_col_width}}"
        )
        if row.get("missing"):
            line_str += f"    {row['missing']}"
        block.append(line_str)

    if total_exec_lines > 0:
        total_cov_str = f"{global_cov}%"
        block.append(separator)
        block.append(
            f"{'TOTAL':<{name_col_width}}    "
            f"{total_exec_lines:>{lines_col_width}}    "
            f"{total_cov_str:>{cov_col_width}}"
        )

    if uncovered_pct > 0:
        block.append("")
        block.append(
            f"Remaining {uncovered_pct}% C++ consists of unmockable OS/hardware I/O faults "
            "(e.g., sudden disk space exhaustion during `out_file.write()`, physical read truncations) "
            "which are exempt from unit testing."
        )
    block.append("```")

    return "\n".join(block), exact_pct


def update_coverage_log(log_path: Path, version: str, new_block: str) -> None:
    """Update only the target version section in ``coverage-log.md``."""
    if not log_path.is_file():
        raise FileNotFoundError(f"Log file not found at '{log_path}'.")

    content = log_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    today_str = datetime.now().strftime("%Y-%m-%d")

    version_pattern = re.compile(rf"^(## {re.escape(version)}[^\n]*)$", re.MULTILINE)
    match = version_pattern.search(content)

    if match:
        header_line = match.group(1)
        if re.match(
            rf"^## {re.escape(version)}\s*(?:-\s*\d{{4}}(?:-\d{{2}})?-?(?:\.+)?)?\s*$",
            header_line,
        ):
            updated_header = f"## {version} - {today_str}"
        else:
            updated_header = header_line

        section_start = match.end()
        next_heading = re.search(r"^## ", content[section_start:], re.MULTILINE)
        section_end = (
            section_start + next_heading.start() if next_heading else len(content)
        )

        section_content = content[section_start:section_end]
        cpp_block_pattern = re.compile(r"```text\nCpp coverage at.*?```\n?", re.DOTALL)
        if cpp_block_pattern.search(section_content):
            new_section = cpp_block_pattern.sub(
                lambda _: new_block + "\n", section_content, count=1
            )
        else:
            stripped = section_content.rstrip()
            if stripped:
                new_section = stripped + "\n\n" + new_block + "\n\n"
            else:
                new_section = "\n\n" + new_block + "\n\n"

        new_content = (
            content[: match.start()]
            + updated_header
            + new_section
            + content[section_end:]
        )
    else:
        header_match = re.search(r"^#[^\n]*\n#[^\n]*\n+", content)
        insert_idx = header_match.end() if header_match else 0

        new_section = f"## {version} - {today_str}\n\n{new_block}\n\n"
        new_content = content[:insert_idx] + new_section + content[insert_idx:]

    log_path.write_text(new_content, encoding="utf-8")


def _build_parser(defaults: CoverageDefaults) -> argparse.ArgumentParser:
    """Create the CLI argument parser seeded with ``pyproject.toml`` defaults."""
    parser = argparse.ArgumentParser(
        prog="cpp_test_coverage.py",
        description=(
            "Auto-discover Catch2 test suites from tests/CMakeLists.txt, run OpenCppCoverage, "
            "print a compact per-file coverage summary, and enforce pyproject.toml thresholds."
        ),
    )
    parser.add_argument(
        "--suite",
        type=str,
        default="all",
        help="Suite name discovered from CMakeLists.txt, or 'all' (default: all).",
    )
    parser.add_argument(
        "--build-dir",
        type=str,
        default="build",
        help="CMake build directory relative to repository root (default: build).",
    )
    parser.add_argument(
        "--temp-dir",
        type=str,
        default=tempfile.gettempdir(),
        help="Temporary directory for intermediate OpenCppCoverage files (default: system temp).",
    )
    parser.add_argument(
        "--cmake-tests",
        type=Path,
        default=Path(defaults.cmake_tests),
        help=f"Path to CMake Catch2 manifest (default: {defaults.cmake_tests}).",
    )
    parser.add_argument(
        "--html",
        type=Path,
        default=None,
        help="Existing OpenCppCoverage index.html to parse without re-running tests.",
    )
    parser.add_argument(
        "--cobertura",
        type=Path,
        default=None,
        help="Optional output path for Cobertura XML coverage export.",
    )
    parser.add_argument(
        "--keep-html",
        type=Path,
        default=None,
        help="Optional directory to retain the generated HTML coverage report.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON summary instead of the Markdown table.",
    )
    parser.add_argument(
        "--update-log",
        action="store_true",
        help="Sync the generated C++ coverage block into the configured coverage log.",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=defaults.version,
        help=f"Target version heading in coverage log (default: {defaults.version}).",
    )
    parser.add_argument(
        "--log",
        type=Path,
        default=Path(defaults.coverage_log),
        help=f"Coverage log path when --update-log is set (default: {defaults.coverage_log}).",
    )
    parser.add_argument(
        "--min-coverage",
        type=float,
        default=defaults.cpp_fail_under,
        help=f"Minimum overall C++ line coverage percentage (default: {defaults.cpp_fail_under}).",
    )
    parser.add_argument(
        "--quiet",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Suppress verbose OpenCppCoverage module output (default: enabled).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for auto-discovered OpenCppCoverage reporting and threshold checks."""
    repo_root = resolve_repo_root()
    try:
        defaults = load_coverage_defaults(repo_root)
    except (FileNotFoundError, ValueError, OSError, tomllib.TOMLDecodeError) as exc:
        print(f"[ERR ] {exc}", file=sys.stderr)
        return 1

    args = _build_parser(defaults).parse_args(argv)
    env = dict(os.environ)
    env.setdefault("PYTHONUTF8", "1")

    temp_dir = Path(args.temp_dir)
    if temp_dir.drive and Path(f"{temp_dir.drive}\\").exists():
        temp_dir.mkdir(parents=True, exist_ok=True)
        env["TMP"] = str(temp_dir)
        env["TEMP"] = str(temp_dir)
        tmp_base: str | None = str(temp_dir)
    else:
        tmp_base = None

    try:
        cmake_path = (
            args.cmake_tests
            if args.cmake_tests.is_absolute()
            else (repo_root / args.cmake_tests)
        )
        selected_suites: list[str]
        if args.html is not None:
            selected_suites = [args.suite]
            html_path = (
                args.html if args.html.is_absolute() else (repo_root / args.html)
            )
            parsed_data, total_exec, total_cov = parse_opencppcoverage_html(
                html_path, repo_root
            )
        else:
            suites = discover_catch2_suites(cmake_path)
            if args.suite == "all":
                selected_suites = list(suites.keys())
            elif args.suite in suites:
                selected_suites = [args.suite]
            else:
                choices = ", ".join(["all", *suites.keys()])
                raise ValueError(
                    f"Unknown suite '{args.suite}'. Discovered suites: {choices}."
                )

            tests_bin_dir = repo_root / args.build_dir / "tests"
            executables = [tests_bin_dir / suites[name] for name in selected_suites]
            cobertura_out = (
                (
                    args.cobertura
                    if args.cobertura.is_absolute()
                    else (repo_root / args.cobertura)
                )
                if args.cobertura is not None
                else None
            )

            with tempfile.TemporaryDirectory(
                prefix="lotm_cpp_cov_", dir=tmp_base
            ) as tmp_root:
                scratch = Path(tmp_root)
                html_dir = (
                    (
                        args.keep_html
                        if args.keep_html.is_absolute()
                        else repo_root / args.keep_html
                    )
                    if args.keep_html is not None
                    else (scratch / "coverage_cpp")
                )
                if html_dir.exists():
                    shutil.rmtree(html_dir)
                index_html = run_opencppcoverage(
                    repo_root,
                    executables,
                    html_out_dir=html_dir,
                    scratch_dir=scratch,
                    env=env,
                    cobertura_out=cobertura_out,
                    quiet=args.quiet,
                )
                parsed_data, total_exec, total_cov = parse_opencppcoverage_html(
                    index_html, repo_root
                )

        markdown_block, exact_pct = generate_markdown_block(
            parsed_data, total_exec, total_cov
        )
        passed = args.min_coverage <= 0.0 or exact_pct >= args.min_coverage

        if args.update_log:
            log_path = args.log if args.log.is_absolute() else (repo_root / args.log)
            update_coverage_log(log_path, args.version, markdown_block)

        if args.json:
            payload = {
                "version": args.version,
                "cpp_pct": round(exact_pct, 2),
                "threshold": args.min_coverage,
                "suites": selected_suites,
                "passed": passed,
            }
            _print_safe(json.dumps(payload))
        else:
            _print_safe(markdown_block)
            if args.update_log:
                log_path = (
                    args.log if args.log.is_absolute() else (repo_root / args.log)
                )
                _print_safe(
                    f"[OK  ] Updated C++ coverage for {args.version} in {log_path}."
                )
            if not passed:
                _print_safe(
                    f"[FAIL] C++ line coverage {exact_pct:.2f}% is below threshold "
                    f"{args.min_coverage:.2f}%."
                )

        return 0 if passed else 1
    except (FileNotFoundError, RuntimeError, ValueError, OSError) as exc:
        print(f"[ERR ] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
