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

        // Verify compile-time G_OBJECT_L3 contains both StructuredValue rules at the tail
        const auto& object_l3_rules = schema_tables::G_OBJECT_L3;
        REQUIRE(object_l3_rules.size() >= 2);
        CHECK(object_l3_rules[object_l3_rules.size() - 2].kind == DelimiterKind::StructuredValue);
        CHECK(object_l3_rules[object_l3_rules.size() - 2].raw == "= OVERRIDE");
        CHECK(object_l3_rules[object_l3_rules.size() - 1].kind == DelimiterKind::StructuredValue);
        CHECK(object_l3_rules[object_l3_rules.size() - 1].raw == "= FCurve");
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

TEST_CASE("DelimiterGroup .rodata views, optional levels, prevalidation, move safety, and equality", "[ini][schema][delimiter_group]") {
    constexpr auto single_idx_opt = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL);
    constexpr auto object_idx_opt = find_builtin_group_index(schema_tables::G_OBJECT);
    constexpr auto army_idx_opt = find_builtin_group_index(schema_tables::G_ARMY_SUMMARY_DESCRIPTION);
    STATIC_REQUIRE(single_idx_opt.has_value());
    STATIC_REQUIRE(object_idx_opt.has_value());
    STATIC_REQUIRE(army_idx_opt.has_value());
    STATIC_REQUIRE_FALSE(find_builtin_group_index(SchemaGroup{}).has_value());

    constexpr std::size_t single_idx = *single_idx_opt;
    constexpr std::size_t object_idx = *object_idx_opt;
    constexpr std::size_t army_idx = *army_idx_opt;

    SECTION("Default empty group and built-in INI groups") {
        const DelimiterGroup empty_grp;
        CHECK(empty_grp.empty());
        CHECK(empty_grp.size() == 0);
        CHECK(empty_grp.origin() == SchemaOrigin::Empty);
        CHECK_FALSE(empty_grp.is_static());
        CHECK_FALSE(empty_grp.schema_index().has_value());
        CHECK(empty_grp.optional_levels().empty());
        CHECK_FALSE(empty_grp.is_optional_level(0));
        CHECK(empty_grp.mandatory_depth_of(0) == 0);
        CHECK(empty_grp.first_schema_index_for_depth(0) == 0);
        CHECK(empty_grp.to_strings().empty());
        CHECK(empty_grp.levels().empty());

        const DelimiterGroup empty_from_vec{ std::vector<std::vector<std::string>>{} };
        CHECK(empty_from_vec.empty());
        CHECK(empty_from_vec.origin() == SchemaOrigin::Empty);
        CHECK(empty_from_vec == empty_grp);

        REQUIRE(DelimiterGroup::builtin_count() == INI_DELIMITER_GROUPS.size());
        CHECK(find_builtin_group_index(schema_tables::G_OBJECT) == object_idx);
        CHECK_FALSE(find_builtin_group_index(SchemaGroup{}).has_value());

        const DelimiterGroup g_object = DelimiterGroup::from_builtin(object_idx);
        CHECK_FALSE(g_object.empty());
        CHECK(g_object.size() == schema_tables::G_OBJECT.size());
        CHECK(g_object.origin() == SchemaOrigin::BuiltinIni);
        CHECK(g_object.is_static());
        REQUIRE(g_object.schema_index().has_value());
        CHECK(*g_object.schema_index() == object_idx);
        CHECK(g_object.levels().data() == INI_DELIMITER_GROUPS[object_idx].data());
        CHECK(g_object[0][0].raw == "Object");
        CHECK(g_object.to_strings().size() == schema_tables::G_OBJECT.size());
        CHECK(g_object == DelimiterGroup::from_builtin_unchecked(object_idx));
        CHECK_FALSE(g_object == DelimiterGroup::from_builtin(single_idx));

        CHECK_THROWS_AS(DelimiterGroup::from_builtin(DelimiterGroup::builtin_count()), std::out_of_range);
    }

    SECTION("Optional-level depth mapping on G_OBJECT and all built-in groups") {
        const DelimiterGroup g_object = DelimiterGroup::from_builtin(object_idx);
        REQUIRE(g_object.size() == schema_tables::G_OBJECT.size());

        // Dynamic parity against schema_tables::G_OBJECT
        for (std::size_t i = 0; i < g_object.size(); ++i) {
            CHECK(g_object.is_optional_level(i) == schema_tables::G_OBJECT[i].optional);
        }
        CHECK_FALSE(g_object.is_optional_level(g_object.size()));
        CHECK(g_object.optional_levels() == std::vector<std::size_t>{ 1 });

        // G_OBJECT depth mapping: Index 0 -> 0, Index 1 (optional wrappers) -> 1, Index 2 (Draw =) -> 1, Index 3 (LodOptions =) -> 2, Index 4 (Animation =) -> 3
        CHECK(g_object.mandatory_depth_of(0) == 0);
        CHECK(g_object.mandatory_depth_of(1) == 1);
        CHECK(g_object.mandatory_depth_of(2) == 1);
        CHECK(g_object.mandatory_depth_of(3) == 2);
        CHECK(g_object.mandatory_depth_of(4) == 3);
        CHECK(g_object.mandatory_depth_of(g_object.size()) == 4);

        CHECK(g_object.first_schema_index_for_depth(-1) == g_object.size());
        CHECK(g_object.first_schema_index_for_depth(0) == 0);
        CHECK(g_object.first_schema_index_for_depth(1) == 1);
        CHECK(g_object.first_schema_index_for_depth(2) == 3);
        CHECK(g_object.first_schema_index_for_depth(3) == 4);
        CHECK(g_object.first_schema_index_for_depth(4) == g_object.size());

        // StructuredValue rules sit at logical depth 2
        const std::size_t l2_idx = g_object.first_schema_index_for_depth(2);
        REQUIRE(l2_idx < g_object.size());
        CHECK(g_object[l2_idx].data() == schema_tables::G_OBJECT_L3.data());

        // Standard groups without optional levels satisfy identity depth mapping
        for (std::size_t grp_idx = 0; grp_idx < DelimiterGroup::builtin_count(); ++grp_idx) {
            const DelimiterGroup grp = DelimiterGroup::from_builtin_unchecked(grp_idx);
            CHECK(grp.size() == INI_DELIMITER_GROUPS[grp_idx].size());
            CHECK_FALSE(grp.is_optional_level(0));
            CHECK_FALSE(grp.is_optional_level(grp.size() - 1));
            if (grp.optional_levels().empty()) {
                for (std::size_t lvl = 0; lvl < grp.size(); ++lvl) {
                    CHECK(grp.mandatory_depth_of(lvl) == static_cast<int>(lvl));
                    CHECK(grp.first_schema_index_for_depth(static_cast<int>(lvl)) == lvl);
                }
            }
        }
    }

    SECTION("Custom DelimiterGroup compiles, sorts, supports optional_levels, preserves SSO/move safety, and compares structurally") {
        std::vector<std::vector<std::string>> raw = {
            { "Root" },
            { "WrapperA", "WrapperB" },
            { "= Curve", "A", "Two Words", "LongerDelimiterNameExceedingSmallStringOptimization" }
        };
        DelimiterGroup custom{ raw, std::vector<std::size_t>{ 1 } };
        // Mutate and clear original input to ensure zero reliance on caller strings
        raw[0][0] = "MUTATED";
        raw.clear();

        CHECK(custom.origin() == SchemaOrigin::Custom);
        CHECK_FALSE(custom.is_static());
        CHECK_FALSE(custom.schema_index().has_value());
        REQUIRE(custom.size() == 3);
        CHECK(custom.optional_levels() == std::vector<std::size_t>{ 1 });
        CHECK_FALSE(custom.is_optional_level(0));
        CHECK(custom.is_optional_level(1));
        CHECK_FALSE(custom.is_optional_level(2));
        CHECK(custom.mandatory_depth_of(0) == 0);
        CHECK(custom.mandatory_depth_of(1) == 1);
        CHECK(custom.mandatory_depth_of(2) == 1);
        CHECK(custom.first_schema_index_for_depth(0) == 0);
        CHECK(custom.first_schema_index_for_depth(1) == 1);
        CHECK(custom.first_schema_index_for_depth(2) == custom.size());

        REQUIRE(custom[2].size() == 4);
        CHECK(custom[2][0].raw == "Two Words");
        CHECK(custom[2][1].raw == "A");
        CHECK(custom[2][2].raw == "LongerDelimiterNameExceedingSmallStringOptimization");
        CHECK(custom[2][3].raw == "= Curve");

        // Copy and move operations preserve valid string_view slices and optional metadata
        DelimiterGroup copied{ custom };
        CHECK(copied == custom);

        DelimiterGroup copy_assigned;
        copy_assigned = copied;
        CHECK(copy_assigned == custom);

        DelimiterGroup moved{ std::move(copied) };
        CHECK(copied.empty());
        CHECK(copied.origin() == SchemaOrigin::Empty);
        CHECK(moved == custom);
        CHECK(moved.optional_levels() == std::vector<std::size_t>{ 1 });

        DelimiterGroup move_assigned;
        move_assigned = std::move(copy_assigned);
        CHECK(copy_assigned.empty());
        CHECK(move_assigned == custom);

        const auto lex_sv = lex_line("Height = Curve Tag1");
        const DelimiterRule* matched = match_delimiter_rule(lex_sv.line_tokens, move_assigned[2]);
        REQUIRE(matched != nullptr);
        CHECK(matched->raw == "= Curve");
        CHECK(matched->kind == DelimiterKind::StructuredValue);

        // Same rules with different optional_levels must not compare equal
        const DelimiterGroup same_rules_mandatory{
            std::vector<std::vector<std::string>>{
                { "Root" },
                { "WrapperA", "WrapperB" },
                { "= Curve", "A", "Two Words", "LongerDelimiterNameExceedingSmallStringOptimization" }
            }
        };
        CHECK_FALSE(custom == same_rules_mandatory);

        // Bare custom rules compile to Arity::Zero, matching built-in G_ARMY_SUMMARY_DESCRIPTION structurally
        const DelimiterGroup custom_army{ std::vector<std::vector<std::string>>{
            { "ArmySummaryDescription" },
            { "UnitCategory" }
        } };
        const DelimiterGroup custom_army_arity_one{ std::vector<std::vector<std::string>>{
            { "ArmySummaryDescription <arg>" },
            { "UnitCategory" }
        } };
        CHECK(custom_army == DelimiterGroup::from_builtin(army_idx));
        CHECK_FALSE(custom_army == custom_army_arity_one);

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
        CHECK_FALSE(custom_army == diff_levels);
        CHECK_FALSE(custom_army == diff_size);
        CHECK_FALSE(custom_army == diff_rule);
    }

    SECTION("Custom DelimiterGroup prevalidation rejects malformed specifications and invalid optional_levels") {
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

        // Invalid optional_levels invariants
        const std::vector<std::vector<std::string>> three_levels = {
            { "L0" },
            { "L1" },
            { "L2" }
        };
        CHECK_THROWS_AS(
            (DelimiterGroup{ std::vector<std::vector<std::string>>{}, std::vector<std::size_t>{ 0 } }),
            std::invalid_argument
        );
        CHECK_THROWS_AS((DelimiterGroup{ three_levels, std::vector<std::size_t>{ 0 } }), std::invalid_argument);
        CHECK_THROWS_AS((DelimiterGroup{ three_levels, std::vector<std::size_t>{ 2 } }), std::invalid_argument);
        CHECK_THROWS_AS((DelimiterGroup{ three_levels, std::vector<std::size_t>{ 3 } }), std::invalid_argument);

        // Exact boundary MAX_DELIMITER_LEN succeeds even with trailing " ="
        CHECK_NOTHROW(make_single(std::string(MAX_DELIMITER_LEN, 'A') + " ="));
        CHECK_NOTHROW(make_single("= " + std::string(MAX_DELIMITER_LEN, 'B')));
    }
}

TEST_CASE("First-character rule bucketing and indexed SchemaLevel matching", "[ini][schema][bucketing]") {
    SECTION("first_char_bucket maps ASCII letters case-insensitively and groups non-alpha/empty into bucket 26") {
        STATIC_REQUIRE(detail::first_char_bucket("Armor") == 0);
        STATIC_REQUIRE(detail::first_char_bucket("alpha") == 0);
        STATIC_REQUIRE(detail::first_char_bucket("Zebra") == 25);
        STATIC_REQUIRE(detail::first_char_bucket("zebra") == 25);
        STATIC_REQUIRE(detail::first_char_bucket("_Custom") == RULE_BUCKET_COUNT - 1);
        STATIC_REQUIRE(detail::first_char_bucket("123Block") == RULE_BUCKET_COUNT - 1);
        STATIC_REQUIRE(detail::first_char_bucket(":Tag") == RULE_BUCKET_COUNT - 1);
        STATIC_REQUIRE(detail::first_char_bucket("") == RULE_BUCKET_COUNT - 1);

        CHECK(detail::first_char_bucket("Object") == 14);
        CHECK(detail::first_char_bucket("_NonAlpha") == RULE_BUCKET_COUNT - 1);
        CHECK(detail::first_char_bucket("") == RULE_BUCKET_COUNT - 1);
    }

    SECTION("CompiledRuleLevel and indexed SchemaLevel handle ConstructClass, StructuredValue, non-alpha buckets, and fast exits") {
        constexpr auto compiled = compile_static_rules(std::to_array<std::string_view>({
            "Object",
            "Draw =",
            "_Custom",
            "= FCurve",
            "= _Special"
            }));

        STATIC_REQUIRE(compiled.size() == 5);
        STATIC_REQUIRE_FALSE(compiled.empty());
        STATIC_REQUIRE(compiled.cc_count == 3);
        STATIC_REQUIRE(compiled.sv_count == 2);
        STATIC_REQUIRE(compiled.data() != nullptr);

        std::size_t iter_count = 0;
        for (const auto& rule : compiled) {
            CHECK(rule.token_count > 0);
            ++iter_count;
        }
        CHECK(iter_count == 5);

        const SchemaLevel indexed_lvl{ compiled };
        CHECK(indexed_lvl.is_indexed());

        const auto m_obj = match_delimiter_rule(lex_line("object Hero").line_tokens, compiled);
        REQUIRE(m_obj != nullptr);
        CHECK(m_obj->raw == "Object");

        const auto m_draw = match_delimiter_rule(lex_line("Draw = W3D").line_tokens, indexed_lvl);
        REQUIRE(m_draw != nullptr);
        CHECK(m_draw->raw == "Draw =");

        const auto m_non_alpha_cc = match_delimiter_rule(lex_line("_Custom Tag1").line_tokens, indexed_lvl);
        REQUIRE(m_non_alpha_cc != nullptr);
        CHECK(m_non_alpha_cc->raw == "_Custom");

        const auto m_sv_eq = match_delimiter_rule(lex_line("Size = FCurve").line_tokens, indexed_lvl);
        REQUIRE(m_sv_eq != nullptr);
        CHECK(m_sv_eq->raw == "= FCurve");

        const auto m_sv_no_eq = match_delimiter_rule(lex_line("Size fcurve").line_tokens, indexed_lvl);
        REQUIRE(m_sv_no_eq != nullptr);
        CHECK(m_sv_no_eq->raw == "= FCurve");

        const auto m_sv_non_alpha = match_delimiter_rule(lex_line("Attr = _Special").line_tokens, indexed_lvl);
        REQUIRE(m_sv_non_alpha != nullptr);
        CHECK(m_sv_non_alpha->raw == "= _Special");

        // Negative cases: empty tokens, empty level, misses, invalid SV keys, missing RHS token
        CHECK(match_delimiter_rule(lex_line("").line_tokens, indexed_lvl) == nullptr);
        CHECK(match_delimiter_rule(lex_line("Object Hero").line_tokens, SchemaLevel{}) == nullptr);
        CHECK(match_delimiter_rule(lex_line("UnknownKey = Value").line_tokens, indexed_lvl) == nullptr);
        CHECK(match_delimiter_rule(lex_line("ObjectMismatch").line_tokens, indexed_lvl) == nullptr);
        CHECK(match_delimiter_rule(lex_line("Size").line_tokens, indexed_lvl) == nullptr);
        CHECK(match_delimiter_rule(lex_line("Size =").line_tokens, indexed_lvl) == nullptr);
        CHECK(match_delimiter_rule(lex_line("End = FCurve").line_tokens, indexed_lvl) == nullptr);
        CHECK(match_delimiter_rule(lex_line("Size = Other").line_tokens, indexed_lvl) == nullptr);

        // sv_count == 0 fast exit on built-in G_SINGLE_LEVEL_L0
        STATIC_REQUIRE(schema_tables::G_SINGLE_LEVEL_L0.sv_count == 0);
        CHECK(match_delimiter_rule(lex_line("Size = FCurve").line_tokens, schema_tables::G_SINGLE_LEVEL_L0) == nullptr);
        const auto m_armor = match_delimiter_rule(lex_line("Armor HeroArmor").line_tokens, schema_tables::G_SINGLE_LEVEL_L0);
        REQUIRE(m_armor != nullptr);
        CHECK(m_armor->raw == "Armor");
    }

    SECTION("Unindexed SchemaLevel falls back to raw-span matching and build_rule_buckets skips empty rules") {
        const std::array<DelimiterRule, 2> raw_arr = {
            compile_delimiter_rule("Object"),
            compile_delimiter_rule("= FCurve")
        };
        const SchemaLevel unindexed_lvl{ raw_arr };
        CHECK_FALSE(unindexed_lvl.is_indexed());

        const auto m_obj = match_delimiter_rule(lex_line("Object Hero").line_tokens, unindexed_lvl);
        REQUIRE(m_obj != nullptr);
        CHECK(m_obj->raw == "Object");

        const auto m_fc = match_delimiter_rule(lex_line("Size = FCurve").line_tokens, unindexed_lvl);
        REQUIRE(m_fc != nullptr);
        CHECK(m_fc->raw == "= FCurve");
        CHECK(match_delimiter_rule(lex_line("Nope = Val").line_tokens, unindexed_lvl) == nullptr);

        // Empty rule (token_count == 0) is ignored during bucketing
        const std::array<DelimiterRule, 2> with_empty = {
            DelimiterRule{},
            compile_delimiter_rule("Alpha")
        };
        std::array<std::uint32_t, RULE_BUCKET_COUNT + 1> cc_off{};
        std::array<std::uint32_t, RULE_BUCKET_COUNT + 1> sv_off{};
        std::array<std::uint32_t, 2> indices{};
        std::uint32_t cc_cnt = 0;
        std::uint32_t sv_cnt = 0;
        detail::build_rule_buckets(with_empty, cc_off, sv_off, indices, cc_cnt, sv_cnt);
        CHECK(cc_cnt == 1);
        CHECK(sv_cnt == 0);
        CHECK(indices[0] == 1);
    }

    SECTION("Custom DelimiterGroup levels are bucket-indexed and match ConstructClass and StructuredValue rules") {
        const DelimiterGroup custom{ std::vector<std::vector<std::string>>{
            { "_Root", "Alpha", "= _Tag", "= Curve" }
        } };
        REQUIRE(custom.size() == 1);
        CHECK(custom[0].is_indexed());

        CHECK(match_delimiter_rule(lex_line("_Root Name").line_tokens, custom[0])->raw == "_Root");
        CHECK(match_delimiter_rule(lex_line("alpha Name").line_tokens, custom[0])->raw == "Alpha");
        CHECK(match_delimiter_rule(lex_line("Key = _Tag").line_tokens, custom[0])->raw == "= _Tag");
        CHECK(match_delimiter_rule(lex_line("Key Curve").line_tokens, custom[0])->raw == "= Curve");
        CHECK(match_delimiter_rule(lex_line("Key = Unmatched").line_tokens, custom[0]) == nullptr);
    }

    SECTION("Indexed matching matches raw-span matching across all built-in INI levels") {
        auto verify_level_parity = [](const SchemaLevel& level) {
            CHECK(level.is_indexed());
            for (const auto& rule : level.rules) {
                const std::string probe = (rule.kind == DelimiterKind::StructuredValue)
                    ? ("SampleKey " + std::string{ rule.raw } + " Arg")
                    : (std::string{ rule.raw } + " Arg");
                const auto lexed = lex_line(probe);
                const DelimiterRule* indexed_match = match_delimiter_rule(lexed.line_tokens, level);
                const DelimiterRule* linear_match = match_delimiter_rule(lexed.line_tokens, level.rules);
                REQUIRE(indexed_match != nullptr);
                CHECK(indexed_match == linear_match);
            }
            };

        for (std::size_t g = 0; g < DelimiterGroup::builtin_count(); ++g) {
            const DelimiterGroup grp = DelimiterGroup::from_builtin_unchecked(g);
            for (const auto& level : grp.levels()) {
                verify_level_parity(level);
            }
        }
    }
}

TEST_CASE("DelimiterGroup canonical PascalCase names, custom names, and validation", "[ini][schema][name]") {
    constexpr auto single_idx = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL).value();
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto fx_ps_idx = find_builtin_group_index(schema_tables::G_FX_PARTICLE_SYSTEM).value();
    constexpr auto fx_list_idx = find_builtin_group_index(schema_tables::G_FX_LIST).value();
    constexpr auto army_idx = find_builtin_group_index(schema_tables::G_ARMY_SUMMARY_DESCRIPTION).value();
    constexpr auto linear_idx = find_builtin_group_index(schema_tables::G_LINEAR_CAMPAIGN).value();

    SECTION("Built-in INI schemas expose non-empty unique PascalCase names") {
        CHECK(DelimiterGroup{}.name().empty());
        CHECK(DelimiterGroup::from_builtin(single_idx).name() == "SingleLevel");
        CHECK(DelimiterGroup::from_builtin(object_idx).name() == "Object");
        CHECK(DelimiterGroup::from_builtin(fx_ps_idx).name() == "FXParticleSystem");
        CHECK(DelimiterGroup::from_builtin(fx_list_idx).name() == "FXList");
        CHECK(DelimiterGroup::from_builtin(army_idx).name() == "ArmySummaryDescription");
        CHECK(DelimiterGroup::from_builtin(linear_idx).name() == "LinearCampaign");

        std::vector<std::string_view> seen;
        seen.reserve(DelimiterGroup::builtin_count());
        for (std::size_t i = 0; i < DelimiterGroup::builtin_count(); ++i) {
            const auto grp = DelimiterGroup::from_builtin_unchecked(i);
            CHECK_FALSE(grp.name().empty());
            CHECK(std::ranges::find(seen, grp.name()) == seen.end());
            seen.push_back(grp.name());
        }
    }

    SECTION("Custom DelimiterGroup stores short and long names safely across copies and moves") {
        const std::vector<std::vector<std::string>> levels = {
            { "ArmySummaryDescription" },
            { "UnitCategory" }
        };

        std::string short_name = "Mod";
        DelimiterGroup short_named{ levels,{}, short_name };
        short_name = "MUTATED";
        CHECK(short_named.name() == "Mod");

        const std::string long_name(64, 'S');
        DelimiterGroup long_named{ levels,{}, long_name };
        CHECK(long_named.name() == long_name);

        // Copy and move preserve valid string_view backing
        DelimiterGroup copied{ short_named };
        CHECK(copied.name() == "Mod");
        DelimiterGroup moved{ std::move(copied) };
        CHECK(copied.name().empty());
        CHECK(moved.name() == "Mod");

        DelimiterGroup move_assigned;
        move_assigned = std::move(long_named);
        CHECK(long_named.name().empty());
        CHECK(move_assigned.name() == long_name);

        // Empty custom group with explicit name retains its name
        DelimiterGroup empty_named{ std::vector<std::vector<std::string>>{},{}, "EmptyProfile" };
        CHECK(empty_named.empty());
        CHECK(empty_named.origin() == SchemaOrigin::Empty);
        CHECK(empty_named.name() == "EmptyProfile");

        // Structural equality ignores name differences
        CHECK(short_named == move_assigned);
        CHECK(short_named == DelimiterGroup::from_builtin(army_idx));
    }

    SECTION("Custom DelimiterGroup rejects invalid names with newlines or overlong lengths") {
        const std::vector<std::vector<std::string>> levels = { { "CustomRoot" } };
        CHECK_NOTHROW(DelimiterGroup(levels, {}, std::string(MAX_DELIMITER_LEN, 'N')));
        CHECK_THROWS_AS(DelimiterGroup(levels, {}, "Bad\nName"), std::invalid_argument);
        CHECK_THROWS_AS(DelimiterGroup(levels, {}, "Bad\rName"), std::invalid_argument);
        CHECK_THROWS_AS(DelimiterGroup(levels, {}, std::string(MAX_DELIMITER_LEN + 1, 'N')), std::invalid_argument);
    }
}

TEST_CASE("Arity constraints, inline template compilation, and DelimiterGroup nesting queries", "[ini][schema][arity][nesting]") {
    constexpr auto object_idx = find_builtin_group_index(schema_tables::G_OBJECT).value();
    constexpr auto fx_ps_idx = find_builtin_group_index(schema_tables::G_FX_PARTICLE_SYSTEM).value();
    constexpr auto single_idx = find_builtin_group_index(schema_tables::G_SINGLE_LEVEL).value();

    SECTION("Arity labels, inline <arg>/<*> templates, and DelimiterRule::matches_arity work at compile time and runtime") {
        STATIC_REQUIRE(arity_label(Arity::Zero) == "0");
        STATIC_REQUIRE(arity_label(Arity::One) == "1");
        STATIC_REQUIRE(arity_label(Arity::Two) == "2");
        STATIC_REQUIRE(arity_label(Arity::Any) == "any");

        CHECK(arity_label(Arity::Zero) == "0");
        CHECK(arity_label(Arity::One) == "1");
        CHECK(arity_label(Arity::Two) == "2");
        CHECK(arity_label(Arity::Any) == "any");

        constexpr auto r0 = compile_delimiter_rule("IdleAnimationState");
        constexpr auto r1 = compile_delimiter_rule("Object <arg>");
        constexpr auto r2 = compile_delimiter_rule("Draw = <arg> <arg>");
        constexpr auto r_any_star = compile_delimiter_rule("AnimationState = <*>");
        constexpr auto r_any_prefix = compile_delimiter_rule("Delimiter2 = <*list>");
        constexpr auto r_any_suffix = compile_delimiter_rule("Delimiter3 = <flags*>");
        constexpr auto r_any_combo = compile_delimiter_rule("Delimiter4 <arg> <*>");

        STATIC_REQUIRE(r0.raw == "IdleAnimationState");
        STATIC_REQUIRE(r0.template_raw == "IdleAnimationState");
        STATIC_REQUIRE(r0.arity == Arity::Zero);

        STATIC_REQUIRE(r1.raw == "Object");
        STATIC_REQUIRE(r1.template_raw == "Object <arg>");
        STATIC_REQUIRE(r1.arity == Arity::One);

        STATIC_REQUIRE(r2.raw == "Draw =");
        STATIC_REQUIRE(r2.template_raw == "Draw = <arg> <arg>");
        STATIC_REQUIRE(r2.arity == Arity::Two);
        STATIC_REQUIRE(r2.expects_equals);

        STATIC_REQUIRE(r_any_star.raw == "AnimationState =");
        STATIC_REQUIRE(r_any_star.arity == Arity::Any);
        STATIC_REQUIRE(r_any_prefix.raw == "Delimiter2 =");
        STATIC_REQUIRE(r_any_prefix.arity == Arity::Any);
        STATIC_REQUIRE(r_any_suffix.raw == "Delimiter3 =");
        STATIC_REQUIRE(r_any_suffix.arity == Arity::Any);
        STATIC_REQUIRE(r_any_combo.raw == "Delimiter4");
        STATIC_REQUIRE(r_any_combo.arity == Arity::Any);

        STATIC_REQUIRE(r0.matches_arity(0));
        STATIC_REQUIRE_FALSE(r0.matches_arity(1));
        STATIC_REQUIRE(r1.matches_arity(1));
        STATIC_REQUIRE_FALSE(r1.matches_arity(0));
        STATIC_REQUIRE_FALSE(r1.matches_arity(2));
        STATIC_REQUIRE(r2.matches_arity(2));
        STATIC_REQUIRE_FALSE(r2.matches_arity(1));
        STATIC_REQUIRE(r_any_star.matches_arity(0));
        STATIC_REQUIRE(r_any_star.matches_arity(4));

        // Runtime evaluations for coverage instrumentation
        CHECK(r0.matches_arity(0));
        CHECK_FALSE(r0.matches_arity(1));
        CHECK(r1.matches_arity(1));
        CHECK_FALSE(r1.matches_arity(0));
        CHECK(r2.matches_arity(2));
        CHECK_FALSE(r2.matches_arity(3));
        CHECK(r_any_star.matches_arity(0));
        CHECK(r_any_star.matches_arity(5));
        CHECK(r_any_prefix.arity == Arity::Any);
        CHECK(r_any_suffix.arity == Arity::Any);

        // Equality distinguishes arity, while ignoring placeholder label names
        CHECK(compile_delimiter_rule("Object <arg>") == compile_delimiter_rule("Object <name>"));
        CHECK(compile_delimiter_rule("AnimationState = <*>") == compile_delimiter_rule("AnimationState = <flags*>"));
        CHECK_FALSE(compile_delimiter_rule("Object <arg>") == compile_delimiter_rule("Object <arg> <arg>"));
        CHECK_FALSE(compile_delimiter_rule("Object") == compile_delimiter_rule("Object <arg>"));

        // Malformed template placeholder syntax is rejected by DelimiterGroup prevalidation
        for (const std::string bad_tpl : {
            "Object <arg",
            "Object arg>",
            "Object <>",
            "Object <   >",
            "Object <a<b>>",
            "Object <arg> Extra",
            "Object <a> <b> <c>",
            "<arg>"
        }) {
            CHECK_THROWS_AS(
                (DelimiterGroup{ std::vector<std::vector<std::string>>{ { bad_tpl } } }),
                std::invalid_argument
            );
        }

        // Spot-check built-in schema arities across Object, FXParticleSystem, and SingleLevel
        const auto obj_rule = match_delimiter_rule(lex_line("Object Hero").line_tokens, schema_tables::G_OBJECT_L0);
        REQUIRE(obj_rule != nullptr);
        CHECK(obj_rule->raw == "Object");
        CHECK(obj_rule->arity == Arity::One);

        const auto child_rule = match_delimiter_rule(lex_line("ChildObject Sub Base").line_tokens, schema_tables::G_OBJECT_L0);
        REQUIRE(child_rule != nullptr);
        CHECK(child_rule->raw == "ChildObject");
        CHECK(child_rule->arity == Arity::Two);

        const auto draw_obj = match_delimiter_rule(lex_line("Draw = W3D Tag").line_tokens, schema_tables::G_OBJECT_L2);
        REQUIRE(draw_obj != nullptr);
        CHECK(draw_obj->raw == "Draw =");
        CHECK(draw_obj->arity == Arity::Two);

        const auto draw_fx = match_delimiter_rule(lex_line("Draw = Default").line_tokens, schema_tables::G_FX_PARTICLE_SYSTEM_L1);
        REQUIRE(draw_fx != nullptr);
        CHECK(draw_fx->raw == "Draw =");
        CHECK(draw_fx->arity == Arity::One);

        const auto override_rule = match_delimiter_rule(lex_line("AddEmotion = OVERRIDE Fear").line_tokens, schema_tables::G_OBJECT_L3);
        REQUIRE(override_rule != nullptr);
        CHECK(override_rule->raw == "= OVERRIDE");
        CHECK(override_rule->arity == Arity::One);

        const auto fcurve_rule = match_delimiter_rule(lex_line("Angle = FCurve").line_tokens, schema_tables::G_OBJECT_L3);
        REQUIRE(fcurve_rule != nullptr);
        CHECK(fcurve_rule->raw == "= FCurve");
        CHECK(fcurve_rule->arity == Arity::Zero);

        const auto ctrl_resizer = match_delimiter_rule(lex_line("ControlBarResizer A B").line_tokens, schema_tables::G_SINGLE_LEVEL_L0);
        REQUIRE(ctrl_resizer != nullptr);
        CHECK(ctrl_resizer->raw == "ControlBarResizer");
        CHECK(ctrl_resizer->arity == Arity::Two);
    }

    SECTION("DelimiterGroup::can_nest handles optional fallthrough, StructuredValue rules, level pinning, and negative cases") {
        const DelimiterGroup empty_grp;
        CHECK_FALSE(empty_grp.can_nest("Object", "Draw"));

        const DelimiterGroup g_object = DelimiterGroup::from_builtin(object_idx);
        CHECK(g_object.can_nest("Object", "AddModule"));
        CHECK(g_object.can_nest("object", "Draw ="));
        CHECK(g_object.can_nest("Object", "Draw"));
        CHECK(g_object.can_nest("AddModule", "Draw ="));
        CHECK_FALSE(g_object.can_nest("AddModule", "ReplaceModule"));
        CHECK(g_object.can_nest("Draw =", "DefaultModelConditionState"));
        CHECK(g_object.can_nest("Behavior", "= FCurve"));
        CHECK(g_object.can_nest("Behavior =", "FCurve"));
        CHECK(g_object.can_nest("Behavior", "= OVERRIDE"));
        CHECK(g_object.can_nest("AnimationState", "Animation ="));
        CHECK_FALSE(g_object.can_nest("Object", "Animation ="));
        CHECK_FALSE(g_object.can_nest("Animation =", "Object"));
        CHECK_FALSE(g_object.can_nest("", "Draw"));
        CHECK_FALSE(g_object.can_nest("Object", " = "));
        CHECK_FALSE(g_object.can_nest("UnknownParent", "Draw"));

        // Explicit level disambiguation (UnitSpecificSounds appears at L2 and L4 in G_OBJECT)
        CHECK(g_object.can_nest("UnitSpecificSounds", "LodOptions =", 2));
        CHECK_FALSE(g_object.can_nest("UnitSpecificSounds", "LodOptions =", 4));
        CHECK_FALSE(g_object.can_nest("Draw", "LodOptions =", 0));
        CHECK_FALSE(g_object.can_nest("Object", "Draw", g_object.size()));

        const DelimiterGroup g_single = DelimiterGroup::from_builtin(single_idx);
        CHECK_FALSE(g_single.can_nest("Armor", "Armor"));

        const DelimiterGroup g_fx_ps = DelimiterGroup::from_builtin(fx_ps_idx);
        CHECK(g_fx_ps.can_nest("FXParticleSystem", "Draw ="));
        CHECK_FALSE(g_fx_ps.can_nest("Draw =", "FXParticleSystem"));
    }

    SECTION("DelimiterGroup::allowed_children returns raw schema strings across root, parent, optional, and level-pinned queries") {
        const DelimiterGroup empty_grp;
        CHECK(empty_grp.allowed_children().empty());
        CHECK(empty_grp.allowed_children("Object").empty());

        const DelimiterGroup g_object = DelimiterGroup::from_builtin(object_idx);

        // Root L0 children
        const auto root_children = g_object.allowed_children();
        CHECK(root_children.size() == schema_tables::G_OBJECT_L0.size());
        CHECK(std::ranges::find(root_children, "Object") != root_children.end());
        CHECK(std::ranges::find(root_children, "ChildObject") != root_children.end());
        CHECK(std::ranges::find(root_children, "ObjectReskin") != root_children.end());

        // Explicit level without parent (level 1 is optional -> includes both L1 and L2)
        const auto l1_reachable = g_object.allowed_children(std::nullopt, 1);
        CHECK(std::ranges::find(l1_reachable, "AddModule") != l1_reachable.end());
        CHECK(std::ranges::find(l1_reachable, "Draw =") != l1_reachable.end());
        CHECK(g_object.allowed_children(std::nullopt, g_object.size()).empty());

        // Parent L0 ("Object") -> includes optional L1 wrappers AND L2 modules
        const auto obj_children = g_object.allowed_children("Object");
        CHECK(std::ranges::find(obj_children, "AddModule") != obj_children.end());
        CHECK(std::ranges::find(obj_children, "ReplaceModule") != obj_children.end());
        CHECK(std::ranges::find(obj_children, "Draw =") != obj_children.end());
        CHECK(std::ranges::find(obj_children, "Behavior =") != obj_children.end());

        // Parent L2 ("Draw" / "Draw =") -> L3 rules including StructuredValue raw specs
        const auto draw_children = g_object.allowed_children("Draw");
        CHECK(std::ranges::find(draw_children, "DefaultModelConditionState") != draw_children.end());
        CHECK(std::ranges::find(draw_children, "AnimationState =") != draw_children.end());
        CHECK(std::ranges::find(draw_children, "= OVERRIDE") != draw_children.end());
        CHECK(std::ranges::find(draw_children, "= FCurve") != draw_children.end());

        // Leaf parent, unknown parent, invalid parent, level-pinned, kind-mismatched, and overlong queries
        CHECK(g_object.allowed_children("Animation =").empty());
        CHECK(g_object.allowed_children("NonExistent").empty());
        CHECK(g_object.allowed_children(" = ").empty());
        CHECK(g_object.allowed_children("= Object").empty());
        CHECK_FALSE(g_object.can_nest("= Object", "Draw"));
        CHECK_FALSE(g_object.can_nest("T1 T2 T3 T4 T5 T6 T7 T8 T9", "Draw"));
        CHECK_FALSE(g_object.can_nest("Object", "T1 T2 T3 T4 T5 T6 T7 T8 T9"));
        CHECK(g_object.allowed_children("T1 T2 T3 T4 T5 T6 T7 T8 T9").empty());
        CHECK(g_object.allowed_children("UnitSpecificSounds", 2).size() == schema_tables::G_OBJECT_L3.size());
        CHECK(g_object.allowed_children("UnitSpecificSounds", 4).empty());
        CHECK(g_object.allowed_children("Draw", 0).empty());
        CHECK(g_object.allowed_children("Object", 99).empty());

        // Deduplicates children when the same parent appears on multiple levels
        const DelimiterGroup dup_custom{ std::vector<std::vector<std::string>>{
            { "Node" },
            { "Node", "SharedChild" },
            { "SharedChild", "DeepLeaf" }
        } };
        const auto deduped = dup_custom.allowed_children("Node");
        CHECK(deduped.size() == 3);
        CHECK(std::ranges::count(deduped, "SharedChild") == 1);
    }
}
