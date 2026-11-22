/**
 * @file tests/cpp/ini/test_schema.cpp
 * @brief Unit tests for compile-time and runtime delimiter schema rules in lotm::ini.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#include <catch2/catch_test_macros.hpp>

#include "ini/schema.hpp"
#include "ini/lexer.hpp"

#include <array>
#include <vector>
#include <string>
#include <string_view>

using namespace lotm::ini;

TEST_CASE("Helpers") {
    SECTION("iequals_ascii") {
        STATIC_REQUIRE(detail::iequals_ascii("BeginScript", "bEgInScRiPt"));
        STATIC_REQUIRE_FALSE(detail::iequals_ascii("Begin", "BeginScript"));
        STATIC_REQUIRE_FALSE(detail::iequals_ascii("End", "Enx"));
    }

    SECTION("is_valid_structured_key guards against operators, directives, quotes, comments, and reserved keywords") {
        STATIC_REQUIRE(detail::is_valid_structured_key("AddEmotion"));
        STATIC_REQUIRE(detail::is_valid_structured_key("Size"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key(""));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("="));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key(":"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("#define"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("\"Quoted\""));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key(";comment"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("//comment"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("End"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("END"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("BeginScript"));
        STATIC_REQUIRE_FALSE(detail::is_valid_structured_key("endscript"));

        // Runtime evaluations for coverage instrumentation
        CHECK(detail::is_valid_structured_key("Alpha"));
        CHECK_FALSE(detail::is_valid_structured_key(""));
        CHECK_FALSE(detail::is_valid_structured_key("="));
        CHECK_FALSE(detail::is_valid_structured_key(":"));
        CHECK_FALSE(detail::is_valid_structured_key("#include"));
        CHECK_FALSE(detail::is_valid_structured_key("\"Text\""));
        CHECK_FALSE(detail::is_valid_structured_key(";cmt"));
        CHECK_FALSE(detail::is_valid_structured_key("//cmt"));
        CHECK_FALSE(detail::is_valid_structured_key("end"));
        CHECK_FALSE(detail::is_valid_structured_key("BeginScript"));
        CHECK_FALSE(detail::is_valid_structured_key("EndScript"));
    }
}

TEST_CASE("Compile-time and runtime delimiter schema rules", "[ini][schema]") {
    SECTION("compile_delimiter_rule handles ConstructClass, StructuredValue, operators, whitespace, and MAX_RULE_TOKENS cap") {
        constexpr auto eq_rule = compile_delimiter_rule("AddEmotion = OVERRIDE");
        STATIC_REQUIRE(eq_rule.kind == DelimiterKind::ConstructClass);
        STATIC_REQUIRE(eq_rule.token_count == 2);
        STATIC_REQUIRE(eq_rule.word_count == 2);
        STATIC_REQUIRE(eq_rule.equals_after_word == 1);
        STATIC_REQUIRE(eq_rule.expects_equals);
        STATIC_REQUIRE(eq_rule.tokens().size() == 2);
        STATIC_REQUIRE(eq_rule.tokens()[0] == "AddEmotion");
        STATIC_REQUIRE(eq_rule.tokens()[1] == "OVERRIDE");

        constexpr auto trailing_eq_rule = compile_delimiter_rule("Draw =");
        STATIC_REQUIRE(trailing_eq_rule.kind == DelimiterKind::ConstructClass);
        STATIC_REQUIRE(trailing_eq_rule.token_count == 1);
        STATIC_REQUIRE(trailing_eq_rule.word_count == 1);
        STATIC_REQUIRE(trailing_eq_rule.equals_after_word == 1);
        STATIC_REQUIRE(trailing_eq_rule.expects_equals);

        constexpr auto sv_rule = compile_delimiter_rule("= FCurve");
        STATIC_REQUIRE(sv_rule.kind == DelimiterKind::StructuredValue);
        STATIC_REQUIRE(sv_rule.token_count == 1);
        STATIC_REQUIRE(sv_rule.word_count == 1);
        STATIC_REQUIRE(sv_rule.equals_after_word == 1);
        STATIC_REQUIRE(sv_rule.expects_equals);
        STATIC_REQUIRE(sv_rule.tokens()[0] == "FCurve");

        constexpr auto sv_multi_rule = compile_delimiter_rule("  =  MULTI   VALUE  ");
        STATIC_REQUIRE(sv_multi_rule.kind == DelimiterKind::StructuredValue);
        STATIC_REQUIRE(sv_multi_rule.token_count == 2);
        STATIC_REQUIRE(sv_multi_rule.word_count == 2);
        STATIC_REQUIRE(sv_multi_rule.equals_after_word == 1);
        STATIC_REQUIRE(sv_multi_rule.expects_equals);
        STATIC_REQUIRE(sv_multi_rule.tokens()[0] == "MULTI");
        STATIC_REQUIRE(sv_multi_rule.tokens()[1] == "VALUE");

        constexpr auto colon_rule = compile_delimiter_rule("  CONTROLBAR : Button  ");
        STATIC_REQUIRE(colon_rule.kind == DelimiterKind::ConstructClass);
        STATIC_REQUIRE(colon_rule.token_count == 3);
        STATIC_REQUIRE(colon_rule.word_count == 2);
        STATIC_REQUIRE(colon_rule.equals_after_word == 0);
        STATIC_REQUIRE_FALSE(colon_rule.expects_equals);
        STATIC_REQUIRE(colon_rule.tokens()[1] == ":");

        constexpr auto empty_rule = compile_delimiter_rule("   \t\r\n ");
        STATIC_REQUIRE(empty_rule.token_count == 0);
        STATIC_REQUIRE(empty_rule.word_count == 0);
        STATIC_REQUIRE_FALSE(empty_rule.expects_equals);

        constexpr auto overflow_rule = compile_delimiter_rule("A = B : C = D : E = F");
        STATIC_REQUIRE(overflow_rule.token_count == MAX_RULE_TOKENS);
        STATIC_REQUIRE(overflow_rule.word_count == 6);
        STATIC_REQUIRE(overflow_rule.equals_after_word == 1);
        STATIC_REQUIRE(overflow_rule.expects_equals);

        // Runtime checks to exercise all compile_delimiter_rule branches in coverage builds
        const auto rt_sv = compile_delimiter_rule("= OVERRIDE");
        CHECK(rt_sv.kind == DelimiterKind::StructuredValue);
        CHECK(rt_sv.expects_equals);
        CHECK(rt_sv.equals_after_word == 1);
        CHECK(rt_sv.tokens().size() == 1);

        const auto rt_colon = compile_delimiter_rule("CONTROLBAR : Button");
        CHECK(rt_colon.token_count == 3);
        CHECK_FALSE(rt_colon.expects_equals);

        const auto rt_empty = compile_delimiter_rule("   \t ");
        CHECK(rt_empty.token_count == 0);

        const auto rt_overflow = compile_delimiter_rule("A : B : C : D : E : F");
        CHECK(rt_overflow.token_count == MAX_RULE_TOKENS);
        CHECK(rt_overflow.word_count == 6);

        const auto rt_multi_eq = compile_delimiter_rule("A = B = C");
        CHECK(rt_multi_eq.expects_equals);
        CHECK(rt_multi_eq.equals_after_word == 1);
    }

    SECTION("compile_delimiter_rules and compile_static_rules sort ConstructClass before StructuredValue and descending by token count") {
        const std::vector<std::string> raw_list = {
            "= FCurve",
            "SingleToken",
            "   ",
            "= Multi Val",
            "Three = Tokens",
            "Two Tokens"
        };
        const auto compiled = compile_delimiter_rules(raw_list);
        REQUIRE(compiled.size() == 5);
        CHECK(compiled[0].raw == "Three = Tokens");
        CHECK(compiled[1].raw == "Two Tokens");
        CHECK(compiled[2].raw == "SingleToken");
        CHECK(compiled[3].raw == "= Multi Val");
        CHECK(compiled[4].raw == "= FCurve");

        // Verify compile-time G4_L2_RULES contains both StructuredValue rules at the tail
        const auto& g4_l2_rules = schema_tables::G4_L2_RULES;
        REQUIRE(g4_l2_rules.size() >= 2);
        CHECK(g4_l2_rules[g4_l2_rules.size() - 2].kind == DelimiterKind::StructuredValue);
        CHECK(g4_l2_rules[g4_l2_rules.size() - 2].raw == "= OVERRIDE");
        CHECK(g4_l2_rules[g4_l2_rules.size() - 1].kind == DelimiterKind::StructuredValue);
        CHECK(g4_l2_rules[g4_l2_rules.size() - 1].raw == "= FCurve");
    }

    SECTION("match_delimiter_rule handles ConstructClass, StructuredValue, optional '=', precedence, and false-positive guards") {
        const std::vector<std::string> raw_list = {
            "= OVERRIDE",
            "= FCurve",
            "= Multi Val",
            "Draw =",
            "Behavior",
            "Object",
            "Custom = Pair"
        };
        const auto rules = compile_delimiter_rules(raw_list);

        // StructuredValue with '='
        const auto lex_override = lex_line("addemotion = override ModuleTag_01");
        const DelimiterRule* m_override = match_delimiter_rule(lex_override.line_tokens, rules);
        REQUIRE(m_override != nullptr);
        CHECK(m_override->raw == "= OVERRIDE");
        CHECK(m_override->kind == DelimiterKind::StructuredValue);

        // StructuredValue with arbitrary key
        const auto lex_custom_override = lex_line("CustomEmotion = OVERRIDE");
        const DelimiterRule* m_custom_override = match_delimiter_rule(lex_custom_override.line_tokens, rules);
        REQUIRE(m_custom_override != nullptr);
        CHECK(m_custom_override->raw == "= OVERRIDE");

        // StructuredValue without optional '='
        const auto lex_override_no_eq = lex_line("AddEmotion OVERRIDE ModuleTag_01");
        const DelimiterRule* m_override_no_eq = match_delimiter_rule(lex_override_no_eq.line_tokens, rules);
        REQUIRE(m_override_no_eq != nullptr);
        CHECK(m_override_no_eq->raw == "= OVERRIDE");

        // FCurve with and without '='
        const auto lex_fcurve = lex_line("Size = FCurve TopCurve");
        const DelimiterRule* m_fcurve = match_delimiter_rule(lex_fcurve.line_tokens, rules);
        REQUIRE(m_fcurve != nullptr);
        CHECK(m_fcurve->raw == "= FCurve");

        const auto lex_fcurve_no_eq = lex_line("Color fcurve");
        const DelimiterRule* m_fcurve_no_eq = match_delimiter_rule(lex_fcurve_no_eq.line_tokens, rules);
        REQUIRE(m_fcurve_no_eq != nullptr);
        CHECK(m_fcurve_no_eq->raw == "= FCurve");

        // Multi-word StructuredValue with optional internal '='
        const auto lex_multi = lex_line("MyKey = Multi Val Arg1");
        const DelimiterRule* m_multi = match_delimiter_rule(lex_multi.line_tokens, rules);
        REQUIRE(m_multi != nullptr);
        CHECK(m_multi->raw == "= Multi Val");

        const auto lex_multi_eq = lex_line("MyKey = Multi = Val");
        const DelimiterRule* m_multi_eq = match_delimiter_rule(lex_multi_eq.line_tokens, rules);
        REQUIRE(m_multi_eq != nullptr);
        CHECK(m_multi_eq->raw == "= Multi Val");

        // ConstructClass rules take precedence over StructuredValue rules
        const auto lex_obj_override = lex_line("Object OVERRIDE");
        const DelimiterRule* m_obj = match_delimiter_rule(lex_obj_override.line_tokens, rules);
        REQUIRE(m_obj != nullptr);
        CHECK(m_obj->raw == "Object");
        CHECK(m_obj->kind == DelimiterKind::ConstructClass);

        const auto lex_draw_fcurve = lex_line("Draw = FCurve");
        const DelimiterRule* m_draw_fc = match_delimiter_rule(lex_draw_fcurve.line_tokens, rules);
        REQUIRE(m_draw_fc != nullptr);
        CHECK(m_draw_fc->raw == "Draw =");
        CHECK(m_draw_fc->kind == DelimiterKind::ConstructClass);

        const auto lex_draw_no_eq = lex_line("Draw W3DScriptedModelDraw ModuleTag_01");
        const DelimiterRule* m_draw = match_delimiter_rule(lex_draw_no_eq.line_tokens, rules);
        REQUIRE(m_draw != nullptr);
        CHECK(m_draw->raw == "Draw =");
        CHECK(m_draw->expects_equals);

        // Infix '=' on ConstructClass
        const auto lex_infix = lex_line("Custom = Pair Arg");
        const DelimiterRule* m_infix = match_delimiter_rule(lex_infix.line_tokens, rules);
        REQUIRE(m_infix != nullptr);
        CHECK(m_infix->raw == "Custom = Pair");

        // Non-matching lines and false-positive guards
        CHECK(match_delimiter_rule(lex_line("AddEmotion = DIFFERENT").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("Size").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("Size =").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("= FCurve").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line(": FCurve").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("= Draw").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("#define FCurve").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("#include = OVERRIDE").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("\"Quoted\" = FCurve").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("End = FCurve").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("END OVERRIDE").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("BeginScript FCurve").line_tokens, rules) == nullptr);
        CHECK(match_delimiter_rule(lex_line("EndScript OVERRIDE").line_tokens, rules) == nullptr);

        // Empty compiled rule entry (token_count == 0) is safely skipped
        const std::array<DelimiterRule, 2> rules_with_empty = {
            DelimiterRule{},
            compile_delimiter_rule("= FCurve")
        };
        const DelimiterRule* m_skip_empty = match_delimiter_rule(lex_fcurve.line_tokens, rules_with_empty);
        REQUIRE(m_skip_empty != nullptr);
        CHECK(m_skip_empty->raw == "= FCurve");
    }
}
