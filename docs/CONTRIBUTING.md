# Lord-of-the-Mods
# Contributing guide

This guide describes the golden path to configure, build, and test Lord of the Mods from source.

## 1. Initial Setup

Run these steps when setting up the project on a new machine.

**Prerequisites:**
* Windows 11 (x64)
* Ninja 1.10+
* x64 Native Tools Command Prompt (`vcvars64.bat`)
* CMake 3.20+
* Python 3.12+

**Repository & Environment Setup:**

Clone the repository and initialize the working tree:

```cmd
git clone https://github.com/blazejchojnacki/Lord-of-the-Mods.git
```

```cmd
cd Lord-of-the-Mods
```

Create and activate a virtual environment:

```cmd
python -m venv .venv
```
```cmd
.venv\Scripts\activate.bat
```
Install build dependencies:
```cmd
pip install --upgrade pip
```
```cmd
pip install nanobind scikit-build-core mypy ruff build
```

## 2. Development Workflow

When modifying C++ or Python source files, execute the following from the **x64 Native Tools Command Prompt**. We enforce **Ninja** to ensure clean, single-configuration directories.

1. Configure CMake
Build in `Debug` mode for active development and coverage profiling so MSVC generates PDB debug symbols.
```cmd
cmake -B build -S . -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON
```
or use `Release` when benchmarking or building distribution wheels.
```cmd
cmake -B build -S . -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON
```

2. Compile the binary
```cmd
cmake --build build
```
3. Local In-Place Testing
Link the compiled extension directly into your virtual environment seamlessly:
```cmd
pip install -e ".[test]"
```

## 3. Testing & Coverage

Pull requests modifying core logic must maintain >90% test coverage. Always run both test suites and linter checks locally before committing.

### Python (Ruff, Pytest & Doctests)
Run lint and formatting checks with Ruff:
```cmd
ruff check src tests examples tools
```
```cmd
ruff format --check src tests examples tools
```
Run the integration test suite and generate a terminal coverage report:
```cmd
python -m pytest tests/python -v --cov=lotm --cov-report=term-missing
```
Run the interactive documentation examples embedded in the NumPy docstrings:
```cmd
python -m pytest --doctest-modules src/lotm
```

### C++ (Catch2 & OpenCppCoverage)
Run the native C++ unit tests. CTest is recommended for a quick pass/fail summary across `lotm_big_tests`, `lotm_ini_tests`, `lotm_strings_tests`, and `lotm_lua_tests`:
```cmd
ctest --test-dir build --output-on-failure
```
*(Note: To run specific tests or see detailed assertions, execute the binaries directly: `.\build\tests\lotm_big_tests.exe`, `.\build\tests\lotm_ini_tests.exe`, `.\build\tests\lotm_strings_tests.exe`, and `.\build\tests\lotm_lua_tests.exe`)*

**C++ Coverage Generation:**
To generate the line-by-line HTML coverage report (requires `winget install OpenCppCoverage.OpenCppCoverage`). Ensure the project was compiled with `-DCMAKE_BUILD_TYPE=Debug` so that MSVC outputs PDB symbols for OpenCppCoverage.

Run the BIG, INI, and STR suites to export intermediate binary coverage states, then merge with the LUA suite to generate the final HTML report:
```cmd
OpenCppCoverage.exe --sources "%CD%\src" --sources "%CD%\include" --excluded_sources "%CD%\tests" --export_type binary:big_tests.cov -- "%CD%\build\tests\lotm_big_tests.exe"
```
```cmd
OpenCppCoverage.exe --sources "%CD%\src" --sources "%CD%\include" --excluded_sources "%CD%\tests" --input_coverage big_tests.cov --export_type binary:ini_tests.cov -- "%CD%\build\tests\lotm_ini_tests.exe"
```
```cmd
OpenCppCoverage.exe --sources "%CD%\src" --sources "%CD%\include" --excluded_sources "%CD%\tests" --input_coverage ini_tests.cov --export_type binary:strings_tests.cov -- "%CD%\build\tests\lotm_strings_tests.exe"
```
```cmd
OpenCppCoverage.exe --sources "%CD%\src" --sources "%CD%\include" --excluded_sources "%CD%\tests" --input_coverage strings_tests.cov --export_type html:coverage_cpp -- "%CD%\build\tests\lotm_lua_tests.exe"
```
```cmd
start .\coverage_cpp\index.html
```

## 4. Validating Type Stubs & Strict Typing (Mypy)

Type stubs for the native C++ extension (`src/lotm/_core/__init__.pyi`, `big.pyi`, `ini.pyi`, `strings.pyi`, `lua.pyi`) are maintained directly in the repository to provide precise IDE autocomplete and strict typing. Validate the package, stubs, test suite, example scripts, and developer tools with Mypy (matching CI):

```cmd
python -m mypy src/lotm tests examples tools
```
Ensure the marker file exists so Python recognizes the package as typed:
```cmd
type nul > src\lotm\py.typed
```

## 5. Building Distribution Wheels

To compile the self-contained `.whl` package containing the C++ binary and stub definitions for a release:
```cmd
python -m build --wheel
```
The resulting package is stored inside the `dist/` directory.

## 6. Architecture & Targets

The build system is organized into decoupled CMake targets:
- `lotm_core`: Static C++ library providing endian-swapping (`endian.hpp`), UTF-8/glob/NTFS path utilities (`path_utils.hpp`), ASCII helpers (`string_utils.hpp`), `text_utils.hpp`, `StableVector<T>`, `SequenceMixin`, `MMapFile`, `TextEncoding`, `CoreError`, and 32-bit SAGE bounds guards (`sage_limits.hpp`).
- `lotm_big`: Static C++ library implementing `BigArchive`, `BigPacker`, `BigDiff`, `BigOverlay`, atomic writing (`big_writer.cpp`), and transactional `safe_mode` staging (`big_staging.cpp`).
- `lotm_ini`: Static C++ library implementing the zero-copy SAGE `.ini` and `.inc` lexer, compile-time `.rodata` schema tables, AST parser, diagnostics/repair engine, iterative serializer, `#include` virtual chroot validator, and embedded `BeginScript` Lua integration.
- `lotm_strings`: Static C++ library implementing the zero-copy SAGE `.str` localization parser, AST, wildcard queries, and `StrFormatOptions` serializer.
- `lotm_lua`: Static C++ library implementing the zero-copy Lua 4.0 and extensible dialect lexer, iterative structural parser, strict compatibility validator, SAGE API linter, deterministic formatter, minifier, and byte-offset refactoring engine.
- `_core`: The native Python extension module (`.pyd`) exported via `nanobind` under `lotm._core` (`src/bindings/`).
