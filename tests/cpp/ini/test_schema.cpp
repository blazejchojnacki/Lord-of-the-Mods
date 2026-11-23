/**
 * @file tests/cpp/ini/test_schema.cpp
 * @brief Unit tests for compile-time and runtime delimiter schema rules and DelimiterGroup in lotm::ini.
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
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>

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

        // DelimiterRule equality
        STATIC_REQUIRE(eq_rule == compile_delimiter_rule("AddEmotion = OVERRIDE"));
        STATIC_REQUIRE_FALSE(eq_rule == sv_rule);
        STATIC_REQUIRE_FALSE(trailing_eq_rule == compile_delimiter_rule("Draw"));

        // Runtime checks to exercise all compile_delimiter_rule branches in coverage builds
        const auto rt_sv = compile_delimiter_rule("= OVERRIDE");
        CHECK(rt_sv.kind == DelimiterKind::StructuredValue);
        CHECK(rt_sv.expects_equals);
        CHECK(rt_sv.equals_after_word == 1);
        CHECK(rt_sv.tokens().size() == 1);
        CHECK(rt_sv == compile_delimiter_rule("= OVERRIDE"));
        CHECK_FALSE(rt_sv == compile_delimiter_rule("= FCurve"));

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

        // Verify compile-time G4_L2 contains both StructuredValue rules at the tail
        const auto& g4_l2_rules = schema_tables::G4_L2;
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

TEST_CASE("DelimiterGroup .rodata views, prevalidation, move safety, and equality", "[ini][schema][delimiter_group]") {
    SECTION("Default empty group, built-in INI groups, and built-in STR group") {
        const DelimiterGroup empty_grp;
        CHECK(empty_grp.empty());
        CHECK(empty_grp.size() == 0);
        CHECK(empty_grp.origin() == SchemaOrigin::Empty);
        CHECK_FALSE(empty_grp.is_static());
        CHECK_FALSE(empty_grp.is_str_schema());
        CHECK_FALSE(empty_grp.schema_index().has_value());
        CHECK(empty_grp.to_strings().empty());
        CHECK(empty_grp.levels().empty());

        const DelimiterGroup empty_from_vec{ std::vector<std::vector<std::string>>{} };
        CHECK(empty_from_vec.empty());
        CHECK(empty_from_vec.origin() == SchemaOrigin::Empty);
        CHECK(empty_from_vec == empty_grp);

        REQUIRE(DelimiterGroup::builtin_count() == INI_DELIMITER_GROUPS.size());
        REQUIRE(DelimiterGroup::builtin_count() > 4);

        const DelimiterGroup g4 = DelimiterGroup::from_builtin(4);
        CHECK_FALSE(g4.empty());
        CHECK(g4.size() == 4);
        CHECK(g4.origin() == SchemaOrigin::BuiltinIni);
        CHECK(g4.is_static());
        CHECK_FALSE(g4.is_str_schema());
        REQUIRE(g4.schema_index().has_value());
        CHECK(*g4.schema_index() == 4);
        CHECK(g4.levels().data() == INI_DELIMITER_GROUPS[4].data());
        CHECK(g4[0][0].raw == "Object");
        CHECK(g4.to_strings().size() == 4);
        CHECK(g4 == DelimiterGroup::from_builtin_unchecked(4));
        CHECK_FALSE(g4 == DelimiterGroup::from_builtin(0));

        CHECK_THROWS_AS(DelimiterGroup::from_builtin(DelimiterGroup::builtin_count()), std::out_of_range);

        const DelimiterGroup str_grp = DelimiterGroup::from_str_schema();
        CHECK(str_grp.size() == 1);
        CHECK(str_grp.origin() == SchemaOrigin::BuiltinStr);
        CHECK(str_grp.is_static());
        CHECK(str_grp.is_str_schema());
        CHECK_FALSE(str_grp.schema_index().has_value());
        CHECK(str_grp[0].size() == STR_DELIMITER_LEVEL.size());
        CHECK(str_grp.levels().data() == STR_DELIMITER_GROUP.data());
        CHECK(str_grp == DelimiterGroup::from_str_schema());
        CHECK_FALSE(str_grp == g4);
    }

    SECTION("Custom DelimiterGroup compiles, sorts, preserves SSO/move safety, and compares structurally") {
        std::vector<std::vector<std::string>> raw = {
            { "Root" },
            { "= Curve", "A", "Two Words", "LongerDelimiterNameExceedingSmallStringOptimization" }
        };
        DelimiterGroup custom{ raw };
        // Mutate and clear original input to ensure zero reliance on caller strings
        raw[0][0] = "MUTATED";
        raw.clear();

        CHECK(custom.origin() == SchemaOrigin::Custom);
        CHECK_FALSE(custom.is_static());
        CHECK_FALSE(custom.is_str_schema());
        CHECK_FALSE(custom.schema_index().has_value());
        REQUIRE(custom.size() == 2);
        REQUIRE(custom[1].size() == 4);
        CHECK(custom[1][0].raw == "Two Words");
        CHECK(custom[1][1].raw == "A");
        CHECK(custom[1][2].raw == "LongerDelimiterNameExceedingSmallStringOptimization");
        CHECK(custom[1][3].raw == "= Curve");

        // Copy and move operations preserve valid string_view slices
        DelimiterGroup copied{ custom };
        CHECK(copied == custom);

        DelimiterGroup copy_assigned;
        copy_assigned = copied;
        CHECK(copy_assigned == custom);

        DelimiterGroup moved{ std::move(copied) };
        CHECK(copied.empty());
        CHECK(copied.origin() == SchemaOrigin::Empty);
        CHECK(moved == custom);

        DelimiterGroup move_assigned;
        move_assigned = std::move(copy_assigned);
        CHECK(copy_assigned.empty());
        CHECK(move_assigned == custom);

        const auto lex_sv = lex_line("Height = Curve Tag1");
        const DelimiterRule* matched = match_delimiter_rule(lex_sv.line_tokens, move_assigned[1]);
        REQUIRE(matched != nullptr);
        CHECK(matched->raw == "= Curve");
        CHECK(matched->kind == DelimiterKind::StructuredValue);

        // Structural equality between custom group and equivalent built-in group (G1)
        const DelimiterGroup custom_g1{ std::vector<std::vector<std::string>>{
            { "ArmySummaryDescription" },
            { "UnitCategory" }
        } };
        CHECK(custom_g1 == DelimiterGroup::from_builtin(1));

        // Structural inequality checks (different level count, different level size, different rule)
        const DelimiterGroup diff_levels{ std::vector<std::vector<std::string>>{
            { "ArmySummaryDescription" }
        } };
        const DelimiterGroup diff_size{ std::vector<std::vector<std::string>>{
            { "ArmySummaryDescription", "Extra" },
            { "UnitCategory" }
        } };
        const DelimiterGroup diff_rule{ std::vector<std::vector<std::string>>{
            { "ArmySummaryDescription" },
            { "DifferentCategory" }
        } };
        CHECK_FALSE(custom_g1 == diff_levels);
        CHECK_FALSE(custom_g1 == diff_size);
        CHECK_FALSE(custom_g1 == diff_rule);
    }

    SECTION("Custom DelimiterGroup prevalidation rejects malformed specifications") {
        auto make_single = [](std::string spec) {
            return DelimiterGroup{ std::vector<std::vector<std::string>>{ { std::move(spec) } } };
            };

        CHECK_THROWS_AS(make_single(""), std::invalid_argument);
        CHECK_THROWS_AS(make_single("   \t  "), std::invalid_argument);
        CHECK_THROWS_AS(make_single("="), std::invalid_argument);
        CHECK_THROWS_AS(make_single("  =  "), std::invalid_argument);
        CHECK_THROWS_AS(make_single(":"), std::invalid_argument);
        CHECK_THROWS_AS(make_single(" : : "), std::invalid_argument);
        CHECK_THROWS_AS(make_single("Bad\nLine"), std::invalid_argument);
        CHECK_THROWS_AS(make_single("Bad\rLine"), std::invalid_argument);
        CHECK_THROWS_AS(make_single("Object ; comment"), std::invalid_argument);
        CHECK_THROWS_AS(make_single("Object // comment"), std::invalid_argument);
        CHECK_THROWS_AS(make_single("T1 T2 T3 T4 T5 T6 T7 T8 T9"), std::invalid_argument);
        CHECK_THROWS_AS(make_single(std::string(MAX_DELIMITER_LEN + 1, 'X')), std::invalid_argument);

        // Exact boundary MAX_DELIMITER_LEN succeeds even with trailing " ="
        CHECK_NOTHROW(make_single(std::string(MAX_DELIMITER_LEN, 'A') + " ="));
        CHECK_NOTHROW(make_single("= " + std::string(MAX_DELIMITER_LEN, 'B')));
    }
}
