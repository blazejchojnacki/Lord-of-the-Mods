# Lord-of-the-Mods
# SAGE Engine INI Parser & AST Architecture

The Lord of the Mods (`lotm.ini`) configuration engine provides a high-performance, structurally aware parser for SAGE engine `.ini`, `.inc`, and `.str` files.

Because the SAGE engine utilizes a highly custom configuration format that standard INI parsers (like Python's `configparser`) cannot understand, `lotm` implements a bespoke Abstract Syntax Tree (AST) engine in C++20. This engine is designed to be completely lossless, highly secure, and seamlessly accessible from Python.

## 1. Core Capabilities

*   **100% Lossless Roundtrip Fidelity:** The parser guarantees exact syntactical reconstruction of `.ini`, `.inc`, and `.str` files. Inline comments, standalone comments, `#define` macros, `#include` directives, key-value pairs, and exact block headers are perfectly preserved during serialization. If you parse a file and immediately print it, the output will match the original character-for-character.
*   **Unified `.rodata` Schema Groups (`DelimiterGroup`) with Optional Levels & First-Character Bucketing:** Block-start rules are compiled once at `constexpr` time into `.rodata` `CompiledRuleLevel<N>` tables (`include/ini/schema_rules.hpp` and `include/ini/schema.hpp`), sorted by rule kind (`ConstructClass` before `StructuredValue`) and descending token count, and indexed into 27 case-insensitive first-character buckets (`a`–`z` plus non-alpha) for O(1) bucketed lookup. Each `SchemaLevel` pairs its compiled rules and bucket index with an `optional` flag supported uniformly on both built-in `.rodata` and custom `DelimiterGroup`s. `ConstructFile` tracks all observed groups in `delimiters` alongside an optional `active_group` index—avoiding per-file heap copies and deduplicating multi-group switches (`G_SINGLE_LEVEL -> G_OBJECT -> G_SINGLE_LEVEL`).
*   **Iterative Serializer:** Serializing an AST back into text (`.print()`) is executed via a flat, non-recursive stack loop. This prevents stack overflow crashes (`RecursionError`) on deeply nested files.
*   **Configurable Formatting & Query/Mutation:** Supports opt-in `FormatOptions` normalization rules alongside fluent block search and property query/mutation methods (`find_block`, `find_all`, `get_value`, `get_all_values`, `set_value`, `remove_value`, `remove_block`).

## 2. The Abstract Syntax Tree (AST)

When a file is parsed, it is converted into an object-oriented AST. You can interact with these nodes directly in Python to analyze or safely mutate mod data.

### Standard Configuration (`.ini`, `.inc`)
*   **`ConstructFile`**: The root document container. It holds the file's primary AST nodes (`items`, including `#define` and `#include` directives in order), observed/active `DelimiterGroup`s (`delimiters` and optional `active_group`), diagnostics (`errors`, `warnings`), and parsing metadata.
*   **`DelimiterGroup`**: Immutable schema handle referencing either compile-time `.rodata` rule tables (`from_builtin`, `from_str_schema`) or prevalidated, move-safe custom delimiter levels with PascalCase schema names (`.name`, e.g., `"SingleLevel"`, `"Object"`, `"StrSchema"`) and optional wrapper level indices (`optional_levels`, `is_optional_level`, `mandatory_depth_of`, `first_schema_index_for_depth`).
*   **`ConstructLevel`**: Represents a nested block (e.g., `Object`, `Weapon`, `Armor`). It contains a `_class`, `name`, `identifier`, and a list of inner `items`.
*   **`ScriptNode`**: An opaque container specifically for `BeginScript ... EndScript` blocks. It preserves raw Lua code lines (`content`) safely.
*   **`IncludeNode`**: Represents a `#include` directive, preserving the raw path string while providing a normalized `.clean_path` property for resolution.
*   **`DefineNode`**: Represents a `#define` preprocessor macro directive (`text` and optional `comment`) inside `AstNode`, preserving relative ordering with `#include` directives and blocks.
*   **`StatementNode`**: A standard key-value assignment or property line (e.g., `Damage = 100`).
*   **`CommentNode`**: A standalone comment line.

### Localization Dictionaries (`.str`)
*   **`StrDocument`**: The root document for a localization file, containing `entries` and capturing any non-strict parsing warnings.
*   **`StrEntry`**: A single localized string block. It contains a `category` (e.g., `OBJECT`, `GUI`), an `identifier`, and a list of inner string statements and comments.

## 3. Handling SAGE Engine Quirks

The parser natively handles the eccentricities of the SAGE engine format:

*   **Quote-Aware & URL-Aware Comments:** The lexer tracks double-quoted string literals (`"..."`). Semicolons (`;`) and double slashes (`//`) inside localized strings are safely ignored. Furthermore, it ignores `//` immediately preceded by a colon, ensuring unquoted URLs (like `http://` in `WebpageURL` blocks) are never accidentally truncated as comments.
*   **Opaque Lua Scripts:** `BeginScript` blocks are intercepted natively. Inner lines are consumed as raw text until `EndScript` is encountered, completely eliminating collisions with Lua's own `end` keywords (a common issue in files like `watertextures.ini`).
*   **Structured-Value Delimiters (`<key> = <delimiter>`):** Schema entries prefixed with `=` (such as `"= OVERRIDE"` and `"= FCurve"` in `G_OBJECT_L3`) compile at `constexpr` time into `StructuredValue` rules that open a `ConstructLevel` for any valid key on the left-hand side (`_class = "<key> ="`, `name = "<delimiter>"`) while giving explicit `ConstructClass` rules precedence.
*   **Multi-Group Switching & Metadata Isolation:** Files mixing top-level schemas (e.g., `Armor` in `G_SINGLE_LEVEL` and `Object` in `G_OBJECT`) dynamically switch `active_group` across deduplicated `.rodata` `DelimiterGroup` handles without overwriting earlier groups. When custom `DelimiterGroup`s are supplied via `construct_with_metadata()`, matching stays strictly isolated to those caller-supplied groups without falling back to built-in tables.
*   **Optional Module-Wrapper Levels (Non-Stackable):** Module wrappers (`AddModule`, `ReplaceModule`, `InheritableModule`) are modeled as an explicit optional schema level (`G_OBJECT_L1`, `optional = true`) rather than hardcoded string checks. Each parser context frame carries its own `schema_level` cursor and matches via `match_with_optional_fallthrough()`:
    *   **Non-stackable by construction:** Matching a wrapper at optional index `1` advances the child frame's `schema_level` to mandatory index `2`, preventing nested wrappers (`AddModule` inside `ReplaceModule`) from opening a second wrapper block.
    *   **Transparent skip & automatic indentation:** When no wrapper is present, matching falls through directly to mandatory index `2` (`Draw =`, `Body =`, `Behavior =`, ...). Because `serializer.cpp` indents strictly by AST nesting depth (`current_level`), serialization automatically adds one indentation level when a wrapper is present and zero when skipped.
    *   **Logical depth mapping for `.inc` files:** `recognize_structure()` maps matched levels via `mandatory_depth_of()` and base-level group switching probes via `first_schema_index_for_depth()`, so `.inc` fragments starting with `ReplaceModule` and `.inc` fragments starting with `Draw =` both resolve to `start_level == 1` and coexist as siblings.
    *   **Structural invariants:** Neither level `0` nor the final level of a group may be marked optional (enforced at compile time for built-in tables and on construction for custom `DelimiterGroup`s).
*   **Multi-Flag Block Headers:** Block headers with two or more trailing tokens (such as `AnimationState = MOVING SPECIAL_ONE DAMAGED`) are handled gracefully: the first token becomes the `name`, and the remaining tokens are joined into the `identifier`.
*   **Closure Token Tolerance:** Safely maps `End`, `END`, and `end` to structural closure rules case-insensitively.

## 4. Security & Safety Constraints

To protect tools and end-users from malicious mod files (e.g., Zip-bombs, path traversal attacks, or memory exhaustion), the parser enforces strict hardware and engine boundaries:

*   **Nesting Depth Guard (`MAX_INI_DEPTH = 16`):** Strictly enforces a maximum nesting limit across standard blocks, optional wrapper blocks, structured-value blocks, and `BeginScript` transitions. Exceeding this depth throws an `IniParseError` to block stack-exhaustion attacks.
*   **Maximum File Size Guard (`MAX_INI_FILE_SIZE = 64 MiB`):** Prevents Out-Of-Memory (OOM) denial-of-service payloads when reading oversized files or memory buffers.
*   **Virtual Chroot Sandboxing (`validate_include`):** Canonicalizes UTF-8 paths relative to the current file's directory or the virtual root (e.g., `data/ini`). It verifies containment within the virtual root, actively blocking Local File Inclusion (LFI) via path traversal (`../`).
*   **Legacy 32-Bit Engine Buffer Limits:** Enforces `SAGE_MAX_BLOCK_NAME_LEN` (256 bytes) on block classes/names and `SAGE_MAX_IDENTIFIER_LEN` (512 bytes) on identifiers. This is enforced across C++ constructors, `DelimiterGroup` prevalidation, parser transitions, and Python property setters to prevent buffer overflows in the 32-bit SAGE executable.
*   **EOF Integrity Checking:** In `strict=True` mode, the parser validates that the final depth matches the starting depth and that all `.str` entries are properly closed, raising an exception on mismatches. Lenient mode (`strict=False`) records these as diagnostics instead.

## 5. Performance & Python Bindings

*   **Zero-Copy `.rodata` Schemas, First-Character Bucketing & Move-Safe Custom Groups:** Built-in INI, INC, and STR `DelimiterGroup` instances point directly into compile-time `.rodata` spans (`INI_DELIMITER_GROUPS`, `STR_DELIMITER_GROUP`) with zero heap allocations and no per-parse rule recompilation. Both `.rodata` `CompiledRuleLevel<N>` tables and custom `DelimiterGroup` levels partition `ConstructClass` and `StructuredValue` rules into 27 case-insensitive first-character buckets so `match_delimiter_rule()` inspects only matching leading-character candidates and exits immediately when a level has no `StructuredValue` rules (`sv_count == 0`). During base-level schema switching, a 64-bit bitmask skips built-in groups already evaluated on the current line. Custom `DelimiterGroup`s store all rule text in a single immutable shared buffer so `std::string_view` slices remain valid across copies and moves without SSO invalidation.
*   **Zero-Copy Lexing, Queries & Encoding Fallbacks:** Files are memory-mapped into read-only pages via Win32 `CreateFileMappingW` using strict UTF-8 path conversions. The parser slices lines into `std::string_view` tokens directly over the contiguous buffer, and AST block queries (`find_block`, `find_all`) match class specifications and whitespace-normalized identifiers via zero-allocation `constexpr` streaming comparisons with `const`-safe templated traversal. Input ingestion strips UTF-8 BOMs and validates UTF-8 in a single zero-allocation pass, transcoding to UTF-8 only when legacy Windows-1252 / Latin-1 bytes are detected.
*   **Buffer Protocol Integration:** The Python API can parse `bytes`, `bytearray`, or `memoryview` objects zero-copy. This allows payloads retrieved directly from a `.big` archive to be parsed into an AST without intermediate string decoding or disk writes.
*   **Pointer Stability & In-Place AST Mutation (`StableVector` + `nanobind` Reference Semantics):** Sequence containers use `StableVector<T>` with `retired_` element retention so pointers to AST nodes remain valid across reallocations, replacements, erasures, and re-parses while the parent container is alive. Container indexing (`node[i]`) and iteration (`for child in node:`) return internal references (`nb::rv_policy::reference_internal`), so modifying a node's property in Python mutates the underlying C++ object directly.
