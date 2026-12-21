/**
 * @file tests/cpp/lua/test_lua_formatter.cpp
 * @brief Unit tests for deterministic idempotent Lua formatting, error fallback, and release minification.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include <lua/ast.hpp>
#include <lua/exceptions.hpp>
#include <lua/formatter.hpp>

#include <string>
#include <string_view>

using namespace lotm::lua;

TEST_CASE("format_lua handles empty input, block expansion, and indentation", "[lua][formatter]") {
    SECTION("Empty input produces empty output with no errors") {
        const LuaFormatResult res = format_lua("");
        REQUIRE(res.formatted_text.empty());
        REQUIRE(res.diagnostics.empty());
        REQUIRE_FALSE(res.had_errors);
        REQUIRE(res == LuaFormatResult{});
    }

    SECTION("expand_single_line_blocks expands control flow and preserves inline anonymous callbacks") {
        const std::string src =
            "if a then b() elseif c then d() else e() end\n"
            "while x do step() end\n"
            "for i=1,10 do work(i) end\n"
            "function obj.sub:fn(x) return x+1 end\n"
            "repeat step() until done\n"
            "run(function() return 1 end)\n";

        LuaFormatOptions expand_opts;
        expand_opts.expand_single_line_blocks = true;
        const LuaFormatResult expanded = format_lua(src, expand_opts);
        REQUIRE_FALSE(expanded.had_errors);

        const std::string expected =
            "if a then\n"
            "    b()\n"
            "elseif c then\n"
            "    d()\n"
            "else\n"
            "    e()\n"
            "end\n"
            "while x do\n"
            "    step()\n"
            "end\n"
            "for i = 1, 10 do\n"
            "    work(i)\n"
            "end\n"
            "function obj.sub:fn(x)\n"
            "    return x + 1\n"
            "end\n"
            "repeat\n"
            "    step()\n"
            "until done\n"
            "run(function() return 1 end)\n";
        REQUIRE(expanded.formatted_text == expected);

        LuaFormatOptions compact_opts;
        compact_opts.expand_single_line_blocks = false;
        const LuaFormatResult compact = format_lua(src, compact_opts);
        REQUIRE_FALSE(compact.had_errors);
        REQUIRE(compact.formatted_text.find("if a then b() elseif c then d() else e() end\n") != std::string::npos);
        REQUIRE(compact.formatted_text.find("while x do step() end\n") != std::string::npos);
    }

    SECTION("Multi-line header continuation, tables, calls, and comments inside groupings") {
        const std::string src =
            "if Prev == \"STATE_A\" or\n"
            "Prev == \"STATE_B\" then\n"
            "local t = {\n"
            "-- entry comment\n"
            "a = 1,\n"
            "b = 2\n"
            "}\n"
            "foo(\n"
            "t[\n"
            "1\n"
            "]\n"
            ")\n"
            "end\n";

        const LuaFormatResult res = format_lua(src);
        REQUIRE_FALSE(res.had_errors);
        const std::string expected =
            "if Prev == \"STATE_A\" or\n"
            "    Prev == \"STATE_B\" then\n"
            "    local t = {\n"
            "        -- entry comment\n"
            "        a = 1,\n"
            "        b = 2\n"
            "    }\n"
            "    foo(\n"
            "        t[\n"
            "            1\n"
            "        ]\n"
            "    )\n"
            "end\n";
        REQUIRE(res.formatted_text == expected);
    }

    SECTION("Multi-line callback indentation aligns end cleanly and is idempotent") {
        const std::string cb1 =
            "foo(\n"
            "function()\n"
            "return 1\n"
            "end\n"
            ")\n";
        const LuaFormatResult r1 = format_lua(cb1);
        REQUIRE_FALSE(r1.had_errors);
        const std::string exp1 =
            "foo(\n"
            "    function()\n"
            "        return 1\n"
            "    end\n"
            ")\n";
        REQUIRE(r1.formatted_text == exp1);
        REQUIRE(format_lua(r1.formatted_text).formatted_text == exp1);

        const std::string cb2 =
            "foo(function()\n"
            "return 1\n"
            "end)\n";
        const LuaFormatResult r2 = format_lua(cb2);
        REQUIRE_FALSE(r2.had_errors);
        const std::string exp2 =
            "foo(function()\n"
            "    return 1\n"
            "end)\n";
        REQUIRE(r2.formatted_text == exp2);
        REQUIRE(format_lua(r2.formatted_text).formatted_text == exp2);
    }
}

TEST_CASE("format_lua operator spacing, comments, blank lines, and base indent", "[lua][formatter][options]") {
    SECTION("normalize_operator_spacing true vs false") {
        const std::string src =
            "local a=1+2-3*4/5^2\n"
            "local b=-1\n"
            "local neg=- -1\n"
            "local c=a- -b\n"
            "local u=%upval\n"
            "local d=not x\n"
            "local s=\"a\"..\"b\"\n"
            "local v=obj.field:method(a,b)\n"
            "local w=f()(1)+t[1](2)+t[ [[key]] ]\n"
            "local e={}\n"
            "local t={a=1,b=2}\n"
            "if (a==1) then b=2 end\n"
            "local f=function(x) return (x+1) end\n"
            "a=1;b=2\n";

        LuaFormatOptions norm;
        norm.expand_single_line_blocks = false;
        norm.normalize_operator_spacing = true;
        const LuaFormatResult res_norm = format_lua(src, norm);
        REQUIRE_FALSE(res_norm.had_errors);
        const std::string expected_norm =
            "local a = 1 + 2 - 3 * 4 / 5 ^ 2\n"
            "local b = -1\n"
            "local neg = - -1\n"
            "local c = a - -b\n"
            "local u = %upval\n"
            "local d = not x\n"
            "local s = \"a\" .. \"b\"\n"
            "local v = obj.field:method(a, b)\n"
            "local w = f()(1) + t[1](2) + t[ [[key]]]\n"
            "local e = {}\n"
            "local t = { a = 1, b = 2 }\n"
            "if (a == 1) then b = 2 end\n"
            "local f = function(x) return (x + 1) end\n"
            "a = 1; b = 2\n";
        REQUIRE(res_norm.formatted_text == expected_norm);
        REQUIRE(format_lua(res_norm.formatted_text, norm).formatted_text == expected_norm);

        LuaFormatOptions keep;
        keep.expand_single_line_blocks = false;
        keep.normalize_operator_spacing = false;
        const LuaFormatResult res_keep = format_lua("local a=1   +   2\n", keep);
        REQUIRE_FALSE(res_keep.had_errors);
        REQUIRE(res_keep.formatted_text == "local a=1   +   2\n");
    }

    SECTION("normalize_comments handles Lua, INI semicolon, INI slash, banners, and empty comments") {
        const std::string src =
            "--foo   \n"
            "---banner\n"
            "--\n"
            ";semi\n"
            ";;double semi\n"
            ";\n"
            "//slash\n"
            "///banner slash\n"
            "//\n"
            "local x = 1 --inline\n";

        LuaFormatOptions opts;
        opts.allow_ini_comments = true;
        opts.normalize_comments = true;
        const LuaFormatResult res = format_lua(src, opts);
        REQUIRE_FALSE(res.had_errors);

        const std::string expected =
            "-- foo\n"
            "---banner\n"
            "--\n"
            "; semi\n"
            ";; double semi\n"
            ";\n"
            "// slash\n"
            "///banner slash\n"
            "//\n"
            "local x = 1 -- inline\n";
        REQUIRE(res.formatted_text == expected);

        opts.normalize_comments = false;
        const LuaFormatResult raw_comments = format_lua("--foo   \n;semi   \n", opts);
        REQUIRE_FALSE(raw_comments.had_errors);
        REQUIRE(raw_comments.formatted_text == "--foo\n;semi\n");
    }

    SECTION("coalesce_blank_lines and base_indent_level") {
        const std::string src =
            "local a = 1\n"
            "\n"
            "\n"
            "\n"
            "local b = 2\n";

        LuaFormatOptions keep_blanks;
        keep_blanks.coalesce_blank_lines = false;
        const LuaFormatResult r_keep = format_lua(src, keep_blanks, 2);
        REQUIRE(r_keep.formatted_text ==
            "        local a = 1\n"
            "\n"
            "\n"
            "\n"
            "        local b = 2\n");

        LuaFormatOptions coalesce;
        coalesce.coalesce_blank_lines = true;
        coalesce.indent = "\t";
        const LuaFormatResult r_coal = format_lua(src, coalesce, 1);
        REQUIRE(r_coal.formatted_text ==
            "\tlocal a = 1\n"
            "\n"
            "\tlocal b = 2\n");
    }
}

TEST_CASE("format_lua idempotency and non-destructive error fallback", "[lua][formatter][idempotency]") {
    SECTION("Strict idempotency across realistic BFME2 BeginScript and scripts.lua snippets") {
        const std::string begin_script =
            "; Transition helper\n"
            "Prev = CurDrawablePrevAnimationState()\n"
            "\n"
            "\n"
            "if Prev == \"STATE_Selected\" or\n"
            "Prev == \"STATE_Idle\" then\n"
            "CurDrawableSetTransitionAnimState(\"TRANS_ToMoving\")\n"
            "elseif Prev == \"STATE_Bored\" then CurDrawableShowSubObject(\"SWORD\")\n"
            "else CurDrawableHideSubObject(\"SWORD\") end\n";

        const LuaFormatOptions canon_ini = LuaFormatOptions::canonical(std::string{ LEVEL_INDENT }, true);
        const LuaFormatResult pass1 = format_lua(begin_script, canon_ini, 2);
        REQUIRE_FALSE(pass1.had_errors);
        const LuaFormatResult pass2 = format_lua(pass1.formatted_text, canon_ini, 2);
        REQUIRE_FALSE(pass2.had_errors);
        REQUIRE(pass2.formatted_text == pass1.formatted_text);

        const std::string scripts_lua =
            "function OnUnitCreated(self)\n"
            "    local upgrades = {\n"
            "        \"Upgrade_ForgedBlades\",\n"
            "        \"Upgrade_HeavyArmor\"\n"
            "    }\n"
            "    for k, v in upgrades do\n"
            "        ObjectGrantUpgrade(self, v)\n"
            "    end\n"
            "end\n";
        const LuaFormatOptions canon = LuaFormatOptions::canonical();
        const LuaFormatResult s1 = format_lua(scripts_lua, canon, 0);
        REQUIRE_FALSE(s1.had_errors);
        const LuaFormatResult s2 = format_lua(s1.formatted_text, canon, 0);
        REQUIRE(s2.formatted_text == s1.formatted_text);
    }

    SECTION("Non-destructive error fallback preserves raw lines at base_indent_level") {
        const std::string broken_syntax = "if a then\n\n    x = 1   \n";
        const LuaFormatResult r1 = format_lua(broken_syntax, LuaFormatOptions{}, 1);
        REQUIRE(r1.had_errors);
        REQUIRE_FALSE(r1.diagnostics.empty());
        REQUIRE(r1.formatted_text == "    if a then\n\n        x = 1\n");

        const std::string compat_err = "local n = #tbl\n";
        const LuaFormatResult r2 = format_lua(compat_err, LuaFormatOptions{}, 0);
        REQUIRE(r2.had_errors);
        REQUIRE(r2.formatted_text == "local n = #tbl\n");
    }
}

TEST_CASE("minify_lua strips comments, preserves required separators, and rejects invalid scripts", "[lua][minify]") {
    SECTION("Strips comments and keeps mandatory Lua token separators") {
        const std::string src =
            "-- header comment\n"
            "local x = 1\n"
            "local y = a - -b\n"
            "local s = 1 .. \"x\" .. 2\n"
            "local p = a .. .5\n"
            "local v = t[ [1] ] + t[ [[key]] ]\n";

        const std::string min = minify_lua(src, false);
        REQUIRE(min.find("--") == std::string::npos);
        REQUIRE(min.find("local x=1") != std::string::npos);
        REQUIRE(min.find("a- -b") != std::string::npos);
        REQUIRE(min.find("1 ..\"x\".. 2") != std::string::npos);
        REQUIRE(min.find("a.. .5") != std::string::npos);
        REQUIRE(min.find("t[ [1]]") != std::string::npos);
        REQUIRE(min.find("t[ [[key]]]") != std::string::npos);
    }

    SECTION("Cross-line call and upvalue disambiguation uses ; without INI comments and newline with INI comments") {
        const std::string src =
            "; ini comment\n"
            "f()\n"
            "(g)()\n";

        const std::string min_ini = minify_lua(src, true);
        REQUIRE(min_ini == "f()\n(g)()");

        const std::string min_std = minify_lua("f()\n(g)()\n", false);
        REQUIRE(min_std == "f();(g)()");

        const std::string upval_src =
            "local y = 1\n"
            "%tbl.x = 2\n";
        REQUIRE(minify_lua(upval_src, false) == "local y=1;%tbl.x=2");
        REQUIRE(minify_lua(upval_src, true) == "local y=1\n%tbl.x=2");
    }

    SECTION("Slash-slash separator and error handling") {
        REQUIRE(minify_lua("local a = x / / y", false) == "local a=x/ /y");

        REQUIRE_THROWS_AS(minify_lua("if x then"), LuaParseError);
        REQUIRE_THROWS_AS(minify_lua("local n = #t"), LuaParseError);

        std::string deep;
        for (std::size_t i = 0; i <= MAX_LUA_DEPTH; ++i) {
            deep += "if x then\n";
        }
        for (std::size_t i = 0; i <= MAX_LUA_DEPTH; ++i) {
            deep += "end\n";
        }
        REQUIRE_THROWS_AS(minify_lua(deep), LuaSecurityError);

        const std::string oversized(MAX_LUA_SCRIPT_SIZE + 1, ' ');
        REQUIRE_THROWS_AS(minify_lua(oversized), LuaSecurityError);
    }
}

TEST_CASE("LuaDocument tracks encoding/line-ending metadata and to_bytes()", "[lua][encoding]") {
    const std::string src = "\xEF\xBB\xBFif x==1 then y() end";
    LuaDocument doc = LuaParser::parse_file("script.lua", true, src);
    CHECK(doc.source_encoding == "utf-8-sig");
    CHECK(doc.source_line_ending == lotm::core::LineEnding::Lf);
    CHECK(doc.has_bom);
    CHECK_FALSE(doc.has_trailing_newline);

    // Formatting via to_bytes(options, preserve_trailing_newline=true) strips trailing newline to match source
    const auto formatted_bytes = doc.to_bytes(LuaFormatOptions{}, std::nullopt, lotm::core::LineEnding::CrLf, true, true);
    CHECK(formatted_bytes.encoding == "utf-8-sig");
    CHECK(formatted_bytes.data == "\xEF\xBB\xBFif x == 1 then\r\n    y()\r\nend");

    // preserve_trailing_newline=false keeps format_lua's trailing newline; encoding="utf-8" suppresses BOM
    const auto utf8_bytes = doc.to_bytes(LuaFormatOptions{}, "utf-8", lotm::core::LineEnding::Lf, true, false);
    CHECK(utf8_bytes.encoding == "utf-8");
    CHECK(utf8_bytes.data == "if x == 1 then\n    y()\nend\n");

    // set_source preserves BOM/line ending and updates trailing newline tracking
    doc.set_source("local a = 1\n", true);
    CHECK(doc.has_bom);
    CHECK(doc.has_trailing_newline);
    doc.reparse(true);
    CHECK(doc.has_bom);
    CHECK(doc.has_trailing_newline);
    CHECK(doc.to_bytes(LuaFormatOptions{}).data == "\xEF\xBB\xBFlocal a = 1\n");
}
