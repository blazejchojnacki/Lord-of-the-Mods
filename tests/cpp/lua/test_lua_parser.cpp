/**
 * @file tests/cpp/lua/test_lua_parser.cpp
 * @brief Unit tests for LuaParser, LuaDocument mutability, structural validation, symbol extraction, and security limits.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <core/path_utils.hpp>
#include <lua/ast.hpp>
#include <lua/exceptions.hpp>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <span>
#include <string>
#include <string_view>
#include <vector>

// Windows specific. Change for POSIX
#include <share.h>

using namespace lotm::lua;
namespace fs = std::filesystem;

namespace {

    class ScopedLuaTempDir {
    public:
        ScopedLuaTempDir() {
            static std::atomic<std::uint64_t> counter{ 0 };
            const auto now = std::chrono::steady_clock::now().time_since_epoch().count();
            const std::string dir_name = "lotm_lua_test_" + std::to_string(now) + "_" + std::to_string(++counter);
            root_ = fs::temp_directory_path() / dir_name;
            fs::create_directories(root_);
        }

        ~ScopedLuaTempDir() {
            std::error_code ec;
            fs::remove_all(root_, ec);
        }

        ScopedLuaTempDir(const ScopedLuaTempDir&) = delete;
        ScopedLuaTempDir& operator=(const ScopedLuaTempDir&) = delete;

        [[nodiscard]] const fs::path& root() const noexcept { return root_; }

        [[nodiscard]] fs::path write_file(std::string_view rel_utf8, std::string_view content) const {
            const fs::path full_path = root_ / lotm::core::utf8_to_path(rel_utf8);
            fs::create_directories(full_path.parent_path());
            std::ofstream out(full_path, std::ios::binary);
            out.write(content.data(), static_cast<std::streamsize>(content.size()));
            out.close();
            return full_path;
        }

    private:
        fs::path root_;
    };

    class ScopedLuaFileLock {
    public:
        explicit ScopedLuaFileLock(const fs::path& path)
            // Windows specific. Change for POSIX
            : handle_(_wfsopen(path.c_str(), L"rb", _SH_DENYRW)) {
        }

        ~ScopedLuaFileLock() {
            if (handle_ != nullptr) {
                std::fclose(handle_);
            }
        }

        ScopedLuaFileLock(const ScopedLuaFileLock&) = delete;
        ScopedLuaFileLock& operator=(const ScopedLuaFileLock&) = delete;

        [[nodiscard]] bool is_locked() const noexcept { return handle_ != nullptr; }

    private:
        std::FILE* handle_{ nullptr };
    };

    [[nodiscard]] std::string make_utf16_bytes(std::string_view ascii_text, bool big_endian) {
        std::string out;
        out.reserve(2 + ascii_text.size() * 2);
        if (big_endian) {
            out.push_back(static_cast<char>(0xFE));
            out.push_back(static_cast<char>(0xFF));
        }
        else {
            out.push_back(static_cast<char>(0xFF));
            out.push_back(static_cast<char>(0xFE));
        }
        for (const char c : ascii_text) {
            if (big_endian) {
                out.push_back('\0');
                out.push_back(c);
            }
            else {
                out.push_back(c);
                out.push_back('\0');
            }
        }
        return out;
    }

    [[nodiscard]] bool has_code(const std::vector<LuaDiagnostic>& diags, std::string_view code) {
        return std::ranges::any_of(diags, [&](const LuaDiagnostic& d) { return d.code == code; });
    }

} // namespace

TEST_CASE("LuaParser file, buffer, encoding, and I/O error handling", "[lua][parser][io]") {
    ScopedLuaTempDir temp;

    SECTION("parse_file handles UTF-8, UTF-8 BOM, UTF-16LE, UTF-16BE, and CP1252") {
        const std::string plain = "local x = 1\n";
        const fs::path utf8_path = temp.write_file("plain.lua", plain);
        const LuaDocument utf8_doc = LuaParser::parse_file(lotm::core::to_utf8(utf8_path));
        REQUIRE_FALSE(utf8_doc.has_errors());
        REQUIRE(utf8_doc.source == plain);
        REQUIRE(utf8_doc.source_encoding == "utf-8");

        const std::string bom_content = std::string("\xEF\xBB\xBF", 3) + plain;
        const fs::path bom_path = temp.write_file("BOM.LUA", bom_content);
        const LuaDocument bom_doc = LuaParser::parse_file(lotm::core::to_utf8(bom_path));
        REQUIRE_FALSE(bom_doc.has_errors());
        REQUIRE(bom_doc.source == plain);
        REQUIRE(bom_doc.source_encoding == "utf-8-sig");

        const fs::path u16le_path = temp.write_file("u16le.lua", make_utf16_bytes(plain, false));
        const LuaDocument u16le_doc = LuaParser::parse_file(lotm::core::to_utf8(u16le_path));
        REQUIRE_FALSE(u16le_doc.has_errors());
        REQUIRE(u16le_doc.source == plain);
        REQUIRE(u16le_doc.source_encoding == "utf-16-le");

        const fs::path u16be_path = temp.write_file("u16be.lua", make_utf16_bytes(plain, true));
        const LuaDocument u16be_doc = LuaParser::parse_file(lotm::core::to_utf8(u16be_path));
        REQUIRE_FALSE(u16be_doc.has_errors());
        REQUIRE(u16be_doc.source == plain);
        REQUIRE(u16be_doc.source_encoding == "utf-16-be");

        // CP1252 byte 0xE9 ('é') inside a Lua comment
        const std::string cp1252_content = "-- caf\xE9\nlocal x = 1\n";
        const LuaDocument cp1252_doc = LuaParser::parse_file(
            "virtual/cp1252.lua", false, cp1252_content
        );
        REQUIRE_FALSE(cp1252_doc.has_errors());
        REQUIRE(cp1252_doc.source_encoding == "cp1252");
        REQUIRE(cp1252_doc.source.find("caf\xC3\xA9") != std::string::npos);
    }

    SECTION("parse_file rejects invalid extensions, missing files, and locked files") {
        REQUIRE_THROWS_AS(LuaParser::parse_file("script.txt"), LuaParseError);
        REQUIRE_THROWS_AS(LuaParser::parse_file("script.ini", false, std::string_view("x = 1")), LuaParseError);

        const fs::path missing = temp.root() / "does_not_exist.lua";
        REQUIRE_THROWS_AS(LuaParser::parse_file(lotm::core::to_utf8(missing)), LuaIoError);

        // Directory with .lua suffix is not a regular file
        const fs::path dir_lua = temp.root() / "folder.lua";
        fs::create_directories(dir_lua);
        REQUIRE_THROWS_AS(LuaParser::parse_file(lotm::core::to_utf8(dir_lua)), LuaIoError);

        // Deterministic Windows exclusive file lock triggers LuaIoError
        const fs::path locked_path = temp.write_file("locked.lua", "local x = 1\n");
        ScopedLuaFileLock lock(locked_path);
        REQUIRE(lock.is_locked());
        REQUIRE_THROWS_AS(LuaParser::parse_file(lotm::core::to_utf8(locked_path)), LuaIoError);
    }

    SECTION("parse_buffer handles valid bytes, empty span, and strict errors") {
        const std::string payload = "local a = 1\n";
        const std::span<const std::uint8_t> bytes(
            reinterpret_cast<const std::uint8_t*>(payload.data()),
            payload.size()
        );
        const LuaDocument doc = LuaParser::parse_buffer("mem/test.lua", bytes, true);
        REQUIRE_FALSE(doc.has_errors());
        REQUIRE(doc.locals.size() == 1);

        const std::span<const std::uint8_t> empty_span{};
        const LuaDocument empty_doc = LuaParser::parse_buffer("mem/empty.lua", empty_span, true);
        REQUIRE_FALSE(empty_doc.has_errors());
        REQUIRE(empty_doc.source.empty());

        const std::string bad = "if x then";
        const std::span<const std::uint8_t> bad_bytes(
            reinterpret_cast<const std::uint8_t*>(bad.data()),
            bad.size()
        );
        REQUIRE_THROWS_AS(LuaParser::parse_buffer("mem/bad.lua", bad_bytes, true), LuaParseError);
    }
}

TEST_CASE("LuaDocument mutability, cloning, printing, and equality", "[lua][parser][document]") {
    LuaDocument doc = LuaParser::parse_string("local x=1\n", "inline.lua");
    REQUIRE(doc.name == "inline.lua");
    REQUIRE_FALSE(doc.has_errors());
    REQUIRE(doc.print() == "local x=1\n");

    LuaFormatOptions fmt;
    REQUIRE(doc.print(fmt) == "local x = 1\n");

    const LuaDocument copy = doc.clone();
    REQUIRE(copy == doc);

    doc.set_source("function foo(a) local y = bar(a, \"s\") return y end\n");
    REQUIRE(doc != copy);
    REQUIRE(doc.functions.size() == 1);
    REQUIRE(doc.functions[0].name == "foo");
    REQUIRE(doc.clone() == doc);

    REQUIRE_THROWS_AS(LuaParser::parse_string("if x then", "strict.lua", true), LuaParseError);

    doc.source = "if x then";
    doc.reparse(false);
    REQUIRE(doc.has_errors());
    REQUIRE(doc.clone() == doc);
    REQUIRE_THROWS_AS(doc.reparse(true), LuaParseError);

    // Strong exception safety: failing set_source(..., true) leaves prior document intact
    LuaDocument safe_doc = LuaParser::parse_string("foo(\"keep\")\n", "safe.lua", true);
    const LuaDocument snapshot = safe_doc.clone();
    REQUIRE_THROWS_AS(safe_doc.set_source("if x then", true), LuaParseError);
    REQUIRE(safe_doc == snapshot);
    const std::string oversized(MAX_LUA_SCRIPT_SIZE + 1, ' ');
    REQUIRE_THROWS_AS(safe_doc.set_source(oversized, true), LuaSecurityError);
    REQUIRE(safe_doc == snapshot);

    // Non-error warning diagnostic does not make has_errors() true
    doc.diagnostics.clear();
    doc.diagnostics.push_back(LuaDiagnostic{ "warn", DiagnosticSeverity::Warning, 1, 1, "w" });
    REQUIRE_FALSE(doc.has_errors());
}

TEST_CASE("LuaParser validates balanced structures and reports all structural errors", "[lua][parser][structure]") {
    SECTION("Valid Lua 4.0 control flow, functions, and groupings") {
        const std::string src =
            "local helper = function(a, b, ...)\n"
            "    if a == 1 then\n"
            "        while b > 0 do\n"
            "            b = b - 1\n"
            "        end\n"
            "    elseif a == 2 then\n"
            "        for i = 1, 10 do\n"
            "            do\n"
            "                local t = { k = i }\n"
            "                local v = t[\"k\"]\n"
            "            end\n"
            "        end\n"
            "    else\n"
            "        for k, v in tbl do\n"
            "            repeat\n"
            "                step(k, v)\n"
            "            until done\n"
            "        end\n"
            "    end\n"
            "end\n"
            "function obj.sub:method(x)\n"
            "    local cb = function() return x end\n"
            "    return cb()\n"
            "end\n";

        const LuaDocument doc = LuaParser::parse_string(src, "valid.lua", true, false);
        REQUIRE_FALSE(doc.has_errors());
        REQUIRE(doc.functions.size() == 3);
        REQUIRE(doc.functions[0].name.empty());
        REQUIRE_FALSE(doc.functions[0].is_local);
        REQUIRE(doc.functions[0].is_vararg);
        REQUIRE(doc.functions[0].params == std::vector<std::string>{ "a", "b" });
        REQUIRE(doc.functions[0].start_line == 1);
        REQUIRE(doc.functions[0].end_line == 20);

        REQUIRE(doc.functions[1].name == "obj.sub:method");
        REQUIRE_FALSE(doc.functions[1].is_local);
        REQUIRE(doc.functions[1].params == std::vector<std::string>{ "x" });

        REQUIRE(doc.functions[2].name.empty());
        REQUIRE(doc.functions[2].params.empty());
    }

    SECTION("Unclosed blocks and missing headers at EOF") {
        const auto d_if = validate_lua("if a");
        REQUIRE(has_code(d_if, DIAG_MISSING_THEN));
        REQUIRE(has_code(d_if, DIAG_UNCLOSED_BLOCK));

        const auto d_while = validate_lua("while a");
        REQUIRE(has_code(d_while, DIAG_MISSING_DO));
        REQUIRE(has_code(d_while, DIAG_UNCLOSED_BLOCK));

        const auto d_for = validate_lua("for i = 1, 10");
        REQUIRE(has_code(d_for, DIAG_MISSING_DO));
        REQUIRE(has_code(d_for, DIAG_UNCLOSED_BLOCK));

        const auto d_elseif = validate_lua("if a then elseif b then");
        REQUIRE(has_code(d_elseif, DIAG_UNCLOSED_BLOCK));

        const auto d_all = validate_lua(
            "function f()\n"
            "    do\n"
            "        repeat\n"
            "            if a then\n"
            "            elseif b then\n"
            "            else\n"
        );
        REQUIRE(has_code(d_all, DIAG_UNCLOSED_BLOCK));
        REQUIRE(d_all.size() >= 4);
    }

    SECTION("Unexpected closers and missing then/do before closers") {
        REQUIRE(has_code(validate_lua("end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("repeat x = 1 end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("until x"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("if x then until x end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("else end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("if x then else else end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("elseif x then end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("if x then else elseif y then end"), DIAG_UNEXPECTED_CLOSER));
        REQUIRE(has_code(validate_lua("then"), DIAG_UNEXPECTED_CLOSER));

        REQUIRE(has_code(validate_lua("if x else end"), DIAG_MISSING_THEN));
        REQUIRE(has_code(validate_lua("if x elseif y then end"), DIAG_MISSING_THEN));
        REQUIRE(has_code(validate_lua("if x end"), DIAG_MISSING_THEN));
        REQUIRE(has_code(validate_lua("while x end"), DIAG_MISSING_DO));
        REQUIRE(has_code(validate_lua("for i = 1, 10 end"), DIAG_MISSING_DO));
    }

    SECTION("Empty conditions, incomplete for headers, and empty repeat-until conditions") {
        REQUIRE(has_code(validate_lua("if then end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("if a then elseif then end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("while do end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("for do end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("for i do end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("for i = do end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("for k, v in do end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("for a, b = 1, 10 do end"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("repeat x() until"), DIAG_EMPTY_CONDITION));
        REQUIRE(has_code(validate_lua("if c then repeat x() until end"), DIAG_EMPTY_CONDITION));
    }

    SECTION("Unmatched grouping delimiters and malformed function signatures") {
        REQUIRE(has_code(validate_lua(")"), DIAG_UNMATCHED_GROUPING));
        REQUIRE(has_code(validate_lua("}"), DIAG_UNMATCHED_GROUPING));
        REQUIRE(has_code(validate_lua("]"), DIAG_UNMATCHED_GROUPING));
        REQUIRE(has_code(validate_lua("(]"), DIAG_UNMATCHED_GROUPING));
        REQUIRE(has_code(validate_lua("{)"), DIAG_UNMATCHED_GROUPING));
        REQUIRE(has_code(validate_lua("[}"), DIAG_UNMATCHED_GROUPING));
        REQUIRE(has_code(validate_lua("local t = ({["), DIAG_UNMATCHED_GROUPING));

        // Malformed function parameter lists emit dedicated diagnostics and recover cleanly
        const LuaDocument bad_fn1 = LuaParser::parse_string("function f(a 123) end");
        REQUIRE(bad_fn1.functions.size() == 1);
        const LuaDocument bad_fn2 = LuaParser::parse_string("function f(a, b");
        REQUIRE(bad_fn2.has_errors());
        const LuaDocument bad_fn3 = LuaParser::parse_string("function foo return 1 end");
        REQUIRE(has_code(bad_fn3.diagnostics, DIAG_MISSING_PARAMS));
        REQUIRE(has_code(validate_lua("function f(..., a) end"), DIAG_INVALID_VARARG));
    }
}

TEST_CASE("LuaParser enforces strict Lua 4.0 dialect compatibility rules", "[lua][parser][compat]") {
    SECTION("Binary modulo % rejected while unary %upval (including cross-line) is accepted") {
        REQUIRE(has_code(validate_lua("local x = a % b"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = 10 % 3"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = (a) % 2"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = t[1] % 2"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = {} % 2"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = nil % 2"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = \"s\" % 2"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = function() end % 2"), DIAG_COMPAT_MODULO_OP));
        REQUIRE(has_code(validate_lua("local x = % 1"), DIAG_COMPAT_MODULO_OP));

        const auto valid_upval = validate_lua(
            "function outer(u, cb, tbl)\n"
            "    return function()\n"
            "        foo()\n"
            "        %cb()\n"
            "        local y = 1\n"
            "        %tbl.x = 2\n"
            "        if c then x() end\n"
            "        %cb()\n"
            "        return %u + 1\n"
            "    end\n"
            "end\n"
        );
        REQUIRE(valid_upval.empty());
    }

    SECTION("local function is rejected in Lua 4.0 while local f = function() is accepted") {
        REQUIRE(has_code(validate_lua("local function g() end"), DIAG_COMPAT_LOCAL_FUNCTION));
        REQUIRE(validate_lua("local g = function() end").empty());
    }

    SECTION("Vararg parameter accepted while body ... expression is rejected") {
        const auto valid_param = validate_lua("function f(a, ...) return arg end");
        REQUIRE(valid_param.empty());

        REQUIRE(has_code(validate_lua("function f(...) return ... end"), DIAG_COMPAT_VARARG_EXPR));
        REQUIRE(has_code(validate_lua("print(...)"), DIAG_COMPAT_VARARG_EXPR));
    }

    SECTION("Generic for rejected while Lua 4.0 table for (including table-returning call) is accepted") {
        REQUIRE(validate_lua("for k, v in tbl do end").empty());
        REQUIRE(validate_lua("for k, v in get_table() do end").empty());
        REQUIRE(validate_lua("for k, v in get_table \"x\" do end").empty());

        REQUIRE(has_code(validate_lua("for k, v in pairs(t) do end"), DIAG_COMPAT_GENERIC_FOR));
        REQUIRE(has_code(validate_lua("for k, v in (pairs(t)) do end"), DIAG_COMPAT_GENERIC_FOR));
        REQUIRE(has_code(validate_lua("for k, v in io.lines \"f\" do end"), DIAG_COMPAT_GENERIC_FOR));
        REQUIRE(has_code(validate_lua("for k, v in next, t do end"), DIAG_COMPAT_GENERIC_FOR));
        REQUIRE(has_code(validate_lua("for a, b, c in t do end"), DIAG_COMPAT_GENERIC_FOR));
        REQUIRE(has_code(validate_lua("for k in t do end"), DIAG_COMPAT_GENERIC_FOR));
        REQUIRE(validate_lua("for k, v in my.pairs(t) do end").empty());
    }

    SECTION("Local function expression commits to outer scope and does not leak into globals") {
        const std::string src =
            "local helper = function(x)\n"
            "    local y = x + 1\n"
            "    return y\n"
            "end\n"
            "print(helper(5))\n";
        const LuaDocument doc = LuaParser::parse_string(src, "local_fn.lua", true, false);
        REQUIRE(doc.diagnostics.empty());
        REQUIRE(std::ranges::find(doc.globals, "helper") == doc.globals.end());
        REQUIRE(std::ranges::find(doc.globals, "print") != doc.globals.end());

        bool found_outer_helper = false;
        for (const auto& loc : doc.locals) {
            if (loc.name == "helper") {
                REQUIRE(loc.scope_depth == 0);
                found_outer_helper = true;
            }
        }
        REQUIRE(found_outer_helper);
    }

    SECTION("goto statement rejected while member/assignment identifiers named goto are allowed") {
        REQUIRE(has_code(validate_lua("goto done"), DIAG_COMPAT_GOTO));
        REQUIRE(validate_lua("obj.goto = 1").empty());
        REQUIRE(validate_lua("obj:goto()").empty());
        REQUIRE(validate_lua("goto = 1").empty());
        REQUIRE(validate_lua("local x = goto\nlabel()").empty());
    }
}

TEST_CASE("LuaParser extracts calls, string args, locals, and deduplicated globals", "[lua][parser][symbols]") {
    const std::string src =
        "local a, b = 1, 2\n"
        "f(a, \"x\")\n"
        "f()\n"
        "outer(inner(\"a\"), { k = 1, 2 }, \"b\", \"c\" .. \"d\")\n"
        "shorthand \"hello\"\n"
        "tbl_call { 1, 2 }\n"
        "obj.sub:run('arg1')\n"
        "unterminated(\"u1\", \"u2\"\n";

    const LuaDocument doc = LuaParser::parse_string(src, "sym.lua", false, false);

    REQUIRE(doc.locals.size() == 2);
    REQUIRE(doc.locals[0].name == "a");
    REQUIRE(doc.locals[1].name == "b");

    // Globals should be deduplicated and exclude locals (`a`, `b`), member names (`sub`, `run`), and table key `k`
    auto has_global = [&](std::string_view name) {
        return std::ranges::find(doc.globals, name) != doc.globals.end();
    };
    REQUIRE(has_global("f"));
    REQUIRE(has_global("outer"));
    REQUIRE(has_global("inner"));
    REQUIRE(has_global("shorthand"));
    REQUIRE(has_global("tbl_call"));
    REQUIRE(has_global("obj"));
    REQUIRE_FALSE(has_global("a"));
    REQUIRE_FALSE(has_global("b"));
    REQUIRE_FALSE(has_global("sub"));
    REQUIRE_FALSE(has_global("run"));
    REQUIRE_FALSE(has_global("k"));

    // Verify extracted call sites
    REQUIRE(doc.calls.size() == 8);

    REQUIRE(doc.calls[0].callee == "f");
    REQUIRE(doc.calls[0].arg_count == 2);
    REQUIRE(doc.calls[0].string_args.size() == 1);
    REQUIRE(doc.calls[0].string_args[0].arg_index == 1);
    REQUIRE(doc.calls[0].string_args[0].value == "x");

    REQUIRE(doc.calls[1].callee == "f");
    REQUIRE(doc.calls[1].arg_count == 0);
    REQUIRE(doc.calls[1].string_args.empty());

    REQUIRE(doc.calls[2].callee == "outer");
    REQUIRE(doc.calls[2].arg_count == 4);
    REQUIRE(doc.calls[2].string_args.size() == 1);
    REQUIRE(doc.calls[2].string_args[0].arg_index == 2);
    REQUIRE(doc.calls[2].string_args[0].value == "b");

    REQUIRE(doc.calls[3].callee == "inner");
    REQUIRE(doc.calls[3].arg_count == 1);
    REQUIRE(doc.calls[3].string_args.size() == 1);
    REQUIRE(doc.calls[3].string_args[0].value == "a");

    REQUIRE(doc.calls[4].callee == "shorthand");
    REQUIRE(doc.calls[4].arg_count == 1);
    REQUIRE(doc.calls[4].string_args.size() == 1);
    REQUIRE(doc.calls[4].string_args[0].value == "hello");

    REQUIRE(doc.calls[5].callee == "tbl_call");
    REQUIRE(doc.calls[5].arg_count == 1);
    REQUIRE(doc.calls[5].string_args.empty());

    REQUIRE(doc.calls[6].callee == "obj.sub:run");
    REQUIRE(doc.calls[6].arg_count == 1);
    REQUIRE(doc.calls[6].string_args.size() == 1);
    REQUIRE(doc.calls[6].string_args[0].value == "arg1");
    REQUIRE(doc.calls[6].string_args[0].style == StringStyle::SingleQuote);

    REQUIRE(doc.calls[7].callee == "unterminated");
    REQUIRE(doc.calls[7].arg_count == 2);
    REQUIRE(doc.calls[7].string_args.size() == 2);

    // Implicit `self` in colon methods and implicit `arg` in vararg functions do not leak into globals
    const LuaDocument implicit_doc = LuaParser::parse_string(
        "function a:b() return self end\n"
        "function f(...) return arg end\n",
        "implicit.lua",
        true
    );
    auto has_implicit_global = [&](std::string_view name) {
        return std::ranges::find(implicit_doc.globals, name) != implicit_doc.globals.end();
    };
    REQUIRE_FALSE(has_implicit_global("self"));
    REQUIRE_FALSE(has_implicit_global("arg"));
}

TEST_CASE("LuaParser enforces MAX_LUA_DEPTH and MAX_LUA_SCRIPT_SIZE security limits", "[lua][parser][security]") {
    SECTION("Exceeding MAX_LUA_DEPTH via nested blocks throws LuaSecurityError") {
        std::string deep_blocks;
        for (std::size_t i = 0; i <= MAX_LUA_DEPTH; ++i) {
            deep_blocks += "if x then\n";
        }
        for (std::size_t i = 0; i <= MAX_LUA_DEPTH; ++i) {
            deep_blocks += "end\n";
        }

        REQUIRE_THROWS_AS(LuaParser::parse_string(deep_blocks), LuaSecurityError);

        LuaDocument doc;
        doc.name = "deep.lua";
        doc.source = deep_blocks;
        REQUIRE_THROWS_AS(doc.reparse(false), LuaSecurityError);

        const auto diags = validate_lua(deep_blocks);
        REQUIRE(has_code(diags, DIAG_DEPTH_EXCEEDED));
    }

    SECTION("Exceeding MAX_LUA_DEPTH via nested grouping delimiters throws LuaSecurityError") {
        std::string deep_parens = "local x = ";
        deep_parens.append(MAX_LUA_DEPTH + 2, '(');
        deep_parens.push_back('1');
        deep_parens.append(MAX_LUA_DEPTH + 2, ')');

        REQUIRE_THROWS_AS(LuaParser::parse_string(deep_parens), LuaSecurityError);
        const auto diags = validate_lua(deep_parens);
        REQUIRE(has_code(diags, DIAG_DEPTH_EXCEEDED));
    }

    SECTION("Exceeding MAX_LUA_SCRIPT_SIZE triggers LuaSecurityError and validate_lua DIAG_SIZE_EXCEEDED") {
        const std::string oversized(MAX_LUA_SCRIPT_SIZE + 1, ' ');

        REQUIRE_THROWS_AS(LuaParser::parse_string(oversized), LuaSecurityError);
        REQUIRE_THROWS_AS(LuaParser::parse_file("big.lua", false, std::string_view(oversized)), LuaSecurityError);

        LuaDocument doc;
        doc.source = oversized;
        REQUIRE_THROWS_AS(doc.reparse(false), LuaSecurityError);

        const auto diags = validate_lua(oversized);
        REQUIRE(diags.size() == 1);
        REQUIRE(diags[0].code == DIAG_SIZE_EXCEEDED);

        // Disk file over MAX_LUA_SCRIPT_SIZE triggers MMapFile FileSizeLimitError -> LuaSecurityError
        ScopedLuaTempDir temp;
        const fs::path big_path = temp.write_file("oversized.lua", oversized);
        REQUIRE_THROWS_AS(LuaParser::parse_file(lotm::core::to_utf8(big_path)), LuaSecurityError);

        // Optional max_bytes ceiling on string, buffer, and disk file
        const std::string small_src = "local x = 1\n";
        const fs::path small_path = temp.write_file("small.lua", small_src);
        CHECK_NOTHROW(LuaParser::parse_file("small.lua", true, std::string_view(small_src), false, DEFAULT_LUA_DIALECT, small_src.size()));
        CHECK_THROWS_AS(LuaParser::parse_file("small.lua", true, std::string_view(small_src), false, DEFAULT_LUA_DIALECT, 4), LuaSecurityError);
        CHECK_THROWS_AS(LuaParser::parse_file(lotm::core::to_utf8(small_path), true, std::nullopt, false, DEFAULT_LUA_DIALECT, 4), LuaSecurityError);
        CHECK_THROWS_AS(LuaParser::parse_file("small.lua", true, std::string_view(small_src), false, DEFAULT_LUA_DIALECT, MAX_LUA_SCRIPT_SIZE + 1), std::invalid_argument);
    }
}
