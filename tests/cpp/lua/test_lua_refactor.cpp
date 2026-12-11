/**
 * @file tests/cpp/lua/test_lua_refactor.cpp
 * @brief Unit tests for byte-offset-accurate Lua string argument and symbol renaming utilities.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <lua/exceptions.hpp>
#include <lua/formatter.hpp>

#include <array>
#include <cstddef>
#include <string>
#include <string_view>

using namespace lotm::lua;

TEST_CASE("rename_string_argument rewrites matching call arguments while preserving style and context", "[lua][refactor][string]") {
    SECTION("Multiple target functions, multiple occurrences, and quote-style preservation") {
        const std::string src =
            "-- CurDrawableShowSubObject(\"OLD_SWORD\")\n"
            "; CurDrawableSetTransitionAnimState(\"OLD_SWORD\")\n"
            "local unrelated = \"OLD_SWORD\"\n"
            "OtherCall(\"OLD_SWORD\")\n"
            "CurDrawableShowSubObject(\"OLD_SWORD\")\n"
            "CurDrawableHideSubObject('OLD_SWORD')\n"
            "CurDrawableSetTransitionAnimState([[OLD_SWORD]])\n"
            "CurDrawableShowSubObject(\"KEEP_ME\")\n";

        const std::array<std::string_view, 3> targets = {
            "CurDrawableShowSubObject",
            "CurDrawableHideSubObject",
            "CurDrawableSetTransitionAnimState"
        };

        std::size_t count = 99;
        const std::string updated = rename_string_argument(
            src, targets, "OLD_SWORD", "NEW_BLADE", true, DEFAULT_LUA_DIALECT, &count
        );

        REQUIRE(count == 3);
        const std::string expected =
            "-- CurDrawableShowSubObject(\"OLD_SWORD\")\n"
            "; CurDrawableSetTransitionAnimState(\"OLD_SWORD\")\n"
            "local unrelated = \"OLD_SWORD\"\n"
            "OtherCall(\"OLD_SWORD\")\n"
            "CurDrawableShowSubObject(\"NEW_BLADE\")\n"
            "CurDrawableHideSubObject('NEW_BLADE')\n"
            "CurDrawableSetTransitionAnimState([[NEW_BLADE]])\n"
            "CurDrawableShowSubObject(\"KEEP_ME\")\n";
        REQUIRE(updated == expected);
    }

    SECTION("Preserves escape characters and CRLF byte offsets") {
        const std::string src =
            "CurDrawableShowSubObject(\"A\\\"B\")\r\n"
            "CurDrawableShowSubObject('A\"B')\r\n";
        const std::array<std::string_view, 1> targets = { "CurDrawableShowSubObject" };

        std::size_t count = 0;
        const std::string updated = rename_string_argument(
            src, targets, "A\"B", "X\"Y", false, DEFAULT_LUA_DIALECT, &count
        );
        REQUIRE(count == 2);
        REQUIRE(updated ==
            "CurDrawableShowSubObject(\"X\\\"Y\")\r\n"
            "CurDrawableShowSubObject('X\"Y')\r\n");

        // UTF-8 BOM prefix must not corrupt byte offsets
        const std::string bom_src = std::string("\xEF\xBB\xBF", 3) + "CurDrawableShowSubObject(\"AXE\")";
        std::size_t bom_count = 0;
        const std::string bom_updated = rename_string_argument(
            bom_src, targets, "AXE", "SWORD", false, DEFAULT_LUA_DIALECT, &bom_count
        );
        REQUIRE(bom_count == 1);
        REQUIRE(bom_updated == "CurDrawableShowSubObject(\"SWORD\")");
    }

    SECTION("Early returns, zero-match no-op, nullptr replacements_out, and oversized guard") {
        const std::array<std::string_view, 1> targets = { "Fn" };
        const std::array<std::string_view, 0> empty_targets{};

        std::size_t count = 5;
        REQUIRE(rename_string_argument("", targets, "A", "B", false, DEFAULT_LUA_DIALECT, &count).empty());
        REQUIRE(count == 0);

        count = 5;
        REQUIRE(rename_string_argument("Fn(\"A\")", empty_targets, "A", "B", false, DEFAULT_LUA_DIALECT, &count) == "Fn(\"A\")");
        REQUIRE(count == 0);

        count = 5;
        REQUIRE(rename_string_argument("Fn(\"A\")", targets, "A", "A", false, DEFAULT_LUA_DIALECT, &count) == "Fn(\"A\")");
        REQUIRE(count == 0);

        // No matches leaves source unchanged and handles nullptr replacements_out
        REQUIRE(rename_string_argument("Fn(\"Z\")", targets, "A", "B", false, DEFAULT_LUA_DIALECT, nullptr) == "Fn(\"Z\")");

        const std::string oversized(MAX_LUA_SCRIPT_SIZE + 1, ' ');
        REQUIRE_THROWS_AS(
            rename_string_argument(oversized, targets, "A", "B"),
            LuaSecurityError
        );
    }
}

TEST_CASE("rename_symbol rewrites standalone identifiers while skipping members, strings, and comments", "[lua][refactor][symbol]") {
    SECTION("Renames standalone symbols and receiver heads while preserving .field and :method") {
        const std::string src =
            "-- old_sym in Lua comment\n"
            "; old_sym in INI comment\n"
            "local s = \"old_sym\"\n"
            "local old_sym = 1\n"
            "obj.old_sym = old_sym + obj:old_sym()\n"
            "old_sym.field = old_sym:method(old_sym)\n"
            "function old_sym(x) return x end\n";

        std::size_t count = 0;
        const std::string updated = rename_symbol(
            src, "old_sym", "new_sym", true, DEFAULT_LUA_DIALECT, &count
        );

        REQUIRE(count == 6);
        const std::string expected =
            "-- old_sym in Lua comment\n"
            "; old_sym in INI comment\n"
            "local s = \"old_sym\"\n"
            "local new_sym = 1\n"
            "obj.old_sym = new_sym + obj:old_sym()\n"
            "new_sym.field = new_sym:method(new_sym)\n"
            "function new_sym(x) return x end\n";
        REQUIRE(updated == expected);

        // Table constructor keys stay untouched while computed keys and values are renamed
        const std::string tbl_src = "local t = { old_name = 1, [old_name] = old_name }";
        std::size_t tbl_count = 0;
        const std::string tbl_updated = rename_symbol(
            tbl_src, "old_name", "new_name", false, DEFAULT_LUA_DIALECT, &tbl_count
        );
        REQUIRE(tbl_count == 2);
        REQUIRE(tbl_updated == "local t = { old_name = 1, [new_name] = new_name }");
    }

    SECTION("Validates identifiers, handles no-ops, and enforces MAX_LUA_SCRIPT_SIZE") {
        REQUIRE_THROWS_AS(rename_symbol("x = 1", "", "y"), LuaParseError);
        REQUIRE_THROWS_AS(rename_symbol("x = 1", "x", ""), LuaParseError);
        REQUIRE_THROWS_AS(rename_symbol("x = 1", "1bad", "y"), LuaParseError);
        REQUIRE_THROWS_AS(rename_symbol("x = 1", "x", "bad-name"), LuaParseError);
        REQUIRE_THROWS_AS(rename_symbol("x = 1", "local", "y"), LuaParseError);
        REQUIRE_THROWS_AS(rename_symbol("x = 1", "x", "end"), LuaParseError);

        // `true` and `false` are valid identifiers in Lua 4.0
        std::size_t count = 0;
        REQUIRE(rename_symbol("local x = true", "true", "FLAG_TRUE", false, DEFAULT_LUA_DIALECT, &count) ==
            "local x = FLAG_TRUE");
        REQUIRE(count == 1);

        // Same name or empty source is a no-op
        count = 9;
        REQUIRE(rename_symbol("x = 1", "x", "x", false, DEFAULT_LUA_DIALECT, &count) == "x = 1");
        REQUIRE(count == 0);

        count = 9;
        REQUIRE(rename_symbol("", "x", "y", false, DEFAULT_LUA_DIALECT, &count).empty());
        REQUIRE(count == 0);

        // Zero matches with nullptr replacements_out
        REQUIRE(rename_symbol("a = 1", "x", "y", false, DEFAULT_LUA_DIALECT, nullptr) == "a = 1");

        const std::string oversized(MAX_LUA_SCRIPT_SIZE + 1, ' ');
        REQUIRE_THROWS_AS(rename_symbol(oversized, "x", "y"), LuaSecurityError);
    }
}
